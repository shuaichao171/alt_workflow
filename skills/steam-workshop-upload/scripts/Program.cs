using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace KleiWorkshopUploader;

internal static class Program
{
    private static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        if (args.Length == 1 && args[0] is "--help" or "-h")
        {
            Console.WriteLine("WorkshopUpload <plan|check|inspect|list|upload> <job.json|query.json>");
            return 0;
        }
        if (args.Length != 2 || args[0] is not ("plan" or "check" or "inspect" or "list" or "upload"))
        {
            Console.Error.WriteLine("用法：WorkshopUpload <plan|check|inspect|list|upload> <job.json|query.json>");
            return 2;
        }
        try
        {
            if (args[0] == "list") { PublishedList.Run(args[1]); return 0; }
            var context = new JobContext(args[1]);
            switch (args[0])
            {
                case "plan": Planner.Create(context); return 0;
                case "check": Planner.Check(context); return 0;
                case "inspect": Inspect(context); return 0;
                default: return Upload(context);
            }
        }
        catch (UploadAuthorizationRequired exception)
        {
            Console.Error.WriteLine("等待用户明确要求上传：" + exception.Message);
            return 5;
        }
        catch (TargetConfirmationRequired exception)
        {
            Console.Error.WriteLine("等待用户确认：" + exception.Message);
            return 4;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("失败：" + exception.Message);
            return 1;
        }
    }

    private static SteamworksWorkshopUploader Uploader() => new(AppContext.BaseDirectory);
    private static void Log(string message) => Console.WriteLine($"[{DateTimeOffset.Now:HH:mm:ss}] {message}");

    private static void Inspect(JobContext context)
    {
        if (context.PublishedId == 0) throw new ArgumentException("inspect 需要一个已有的 workshop_id。");
        WorkshopPublishedItem item = Uploader().GetPublishedItem(context.Job.AppId, context.PublishedId, Log)
            ?? throw new InvalidOperationException("找不到工坊物品，或当前账号无权查询。");
        var details = new
        {
            WorkshopId = item.PublishedFileId.ToString(),
            item.AppId,
            OwnerSteamId = item.OwnerSteamId.ToString(),
            item.Title,
            item.Description,
            item.TitleEnglish,
            item.DescriptionEnglish,
            item.TitleEnglishLoaded,
            item.DescriptionEnglishLoaded,
            item.Tags,
            item.TagsLoaded,
            item.Version,
            item.TimeUpdated,
            item.Visibility,
            item.PreviewUrl
        };
        string path = Path.ChangeExtension(context.ConfigPath, ".inspect.json");
        JobContext.WriteJson(path, details);
        Console.WriteLine(JsonSerializer.Serialize(details, JobContext.JsonOptions));
        Console.WriteLine("只读查询已写入：" + path);
    }

    private static int Upload(JobContext context)
    {
        context.RequireUploadAuthorization();
        context.RequireConfirmedTarget();
        UploadPlan plan = Planner.Check(context);
        UploadJob job = context.Job;
        if (File.Exists(context.ResultPath))
        {
            string previousState = SubmissionProgress.ReadReceiptState(File.ReadAllText(context.ResultPath));
            if (job.Operation == "create")
                throw new InvalidOperationException("此创建任务已有执行回执（状态 " + previousState
                    + "）。先检查回执和 Steam 工坊；已有 ID 时改为 update，避免重复创建。");
            if (previousState is "unknown" or "request_sent")
                Log("上次回执不能证明未提交（旧 submitted=false 也按未知处理）；须先完成回查再决定本次明确的 upload，不自动重发。");
        }

        string attemptId = Guid.NewGuid().ToString("N");
        var previousReceipt = SubmissionProgress.ArchiveReceipt(context.ResultPath, attemptId);
        var uploader = Uploader();
        WorkshopPublishedItem before = null;
        if (context.PublishedId != 0)
        {
            before = uploader.GetPublishedItem(job.AppId, context.PublishedId, Log)
                ?? throw new InvalidOperationException("无法读取上传前的工坊状态，已停止。");
            if (job.UpdateContent && !job.Force && (string.IsNullOrWhiteSpace(before.Version) || before.Version.Trim() == plan.Version))
                throw new InvalidOperationException("工坊旧版本未知或与本地 version 相同。先确认目标并递增版本；明确需要覆盖时设置 force=true 后重新 plan。");
        }

        var item = new WorkshopUploadItem
        {
            AppId = job.AppId,
            PublishedFileId = context.PublishedId,
            ContentFolder = plan.PayloadDirectory ?? "",
            PreviewFile = job.UpdatePreview ? context.Resolve(job.PreviewFile) : "",
            Visibility = job.Visibility ?? before?.Visibility ?? 2,
            Title = job.Title,
            Description = string.IsNullOrWhiteSpace(job.DescriptionFile) ? job.Description : File.ReadAllText(context.Resolve(job.DescriptionFile)),
            Version = plan.Version,
            VersionCompatible = plan.VersionCompatible,
            ChangeNote = job.AppId == 219740 ? "" : job.ChangeNote,
            UpdateContent = job.UpdateContent,
            UpdatePreview = job.UpdatePreview,
            UpdateMetadata = job.UpdateMetadata,
            UpdateTags = job.UpdateTags,
            UpdateVersionMetadata = job.AppId == 322330 && (job.UpdateMetadata || job.UpdateContent && job.UpdateVersionMetadata) && !string.IsNullOrWhiteSpace(plan.Version),
            // The snapshot has already applied the user's selection and official filters.
            UploadRedundantFiles = true
        };
        bool syncVersion = item.UpdateVersionMetadata || job.AppId == 219740 && (job.UpdateContent || job.UpdateMetadata);
        item.UpdateTags |= syncVersion;
        if (item.UpdateTags || item.UpdateMetadata)
        {
            WorkshopTagSafety.RequirePreservedTags(before, job.Tags);
            IEnumerable<string> tags = job.Tags ?? (before?.Tags ?? "").Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
            item.Tags = BuildTags(tags, plan, job, syncVersion, File.ReadAllText(Path.Combine(context.SourceRoot, "modinfo.lua")));
            item.TagsReadyForReplacement = true;
        }

        // Querying Steam may take time. Recheck immediately before any write.
        Planner.Check(context);
        string logPath = Path.ChangeExtension(context.ConfigPath, ".upload.log");
        ulong resultingId = context.PublishedId;
        SubmissionProgress submission = uploader.Submission;
        WorkshopVerification verification = null;
        string phase = "started";
        void Save(string status, string message = "") => JobContext.WriteJson(context.ResultPath, new
        {
            Schema = 2,
            AttemptId = attemptId,
            PreviousReceipt = previousReceipt.Filename,
            PreviousSubmissionState = previousReceipt.State,
            Status = status,
            Operation = job.Operation,
            AppId = job.AppId,
            WorkshopId = resultingId.ToString(),
            Version = plan.Version,
            ConfigSha256 = plan.ConfigSha256,
            SubmissionState = submission.State,
            Submitted = submission.LegacySubmitted,
            Requests = submission.Requests,
            Verification = verification,
            Phase = phase,
            TimeUtc = DateTime.UtcNow,
            Message = message,
            WorkshopUrl = resultingId == 0 ? "" : "https://steamcommunity.com/sharedfiles/filedetails/?id=" + resultingId
        });
        void UploadLog(string message)
        {
            Log(message);
            File.AppendAllText(logPath, $"[{DateTimeOffset.Now:O}] {message}{Environment.NewLine}", new UTF8Encoding(false));
        }
        uploader.ItemCreated = id => { resultingId = id; phase = "created"; Save("created_pending"); };
        submission.Changed = () => { phase = submission.Operation + ":" + submission.State; Save("submission_pending"); };
        Save("started");
        try
        {
            UploadLog($"执行 {job.Operation}，目标 {job.AppId}/{job.WorkshopId}，{plan.Files.Count} 个文件，version={plan.Version}");
            WorkshopUploadResult result = uploader.Upload(item, UploadLog);
            resultingId = result.PublishedFileId;
            phase = result.SubmissionUncertain ? "callback_uncertain" : "submitted";
            Save("submitted_unverified");
            if (result.UserNeedsToAcceptWorkshopLegalAgreement)
            {
                Save("needs_legal_agreement", "Steam 要求接受创意工坊协议；请先处理协议并查询实际结果。");
                return 3;
            }
            verification = WorkshopVerification.Run(item, resultingId, before,
                () => uploader.GetPublishedItem(item.AppId, resultingId, UploadLog), UploadLog, () => Thread.Sleep(5000));
            if (verification.Status == "incomplete")
            {
                phase = "verification_incomplete";
                Save("verification_incomplete", "发布调用已执行，但存在未核验项；请检查 verification，不要因此自动重传。");
                UploadLog("已提交，核验尚未完成：" + verification.Summary);
                return verification.ExitCode;
            }
            if (verification.Status != "verified")
            {
                submission.MarkUncertain();
                phase = "verification_mismatch";
                Save("submitted_unverified", verification.Summary + "。先 inspect/检查工坊，不要自动重复提交。");
                UploadLog("已提交，但回查字段尚不符合预期：" + verification.Summary);
                return verification.ExitCode;
            }
            submission.ConfirmVerified();
            phase = "verified";
            Save("verified");
            UploadLog("上传并复查成功，工坊 ID=" + resultingId);
            try
            {
                // 绑定标记：点开头文件，不进入上传内容；后续上传可用 target_source=marker 直连。
                context.WriteTargetMarker(resultingId, job.UpdateMetadata ? job.Title : before?.Title ?? "", plan.Version);
            }
            catch (Exception markerException)
            {
                UploadLog("写入绑定标记失败（上传已成功，不影响结果）：" + markerException.Message);
            }
            return 0;
        }
        catch (Exception exception)
        {
            submission.MarkUncertain();
            Save(submission.State == "confirmed" ? "verified" : submission.State == "not_started"
                ? "failed_not_started" : "failed_or_uncertain", exception.Message);
            throw;
        }
    }

    private static string[] BuildTags(IEnumerable<string> original, UploadPlan plan, UploadJob job, bool syncVersion, string lua)
    {
        var tags = original.Where(t => !string.IsNullOrWhiteSpace(t)).Select(t => t.Trim()).ToList();
        if (syncVersion)
        {
            tags.RemoveAll(t => Regex.IsMatch(t, @"^version(?:_compatible)?\s*[:=]", RegexOptions.IgnoreCase));
            if (!string.IsNullOrWhiteSpace(plan.Version)) tags.Add("version:" + plan.Version);
            if (job.AppId == 322330 && !string.IsNullOrWhiteSpace(plan.VersionCompatible)) tags.Add("version_compatible:" + plan.VersionCompatible);
        }
        if (job.AppId == 219740 && (job.UpdateContent || job.UpdateMetadata))
        {
            tags.RemoveAll(t => t is "Reign of Giants Compatible" or "Shipwrecked Compatible" or "Hamlet Compatible");
            tags.Add("item");
            foreach (var pair in new[] { ("reign_of_giants_compatible", "Reign of Giants Compatible"), ("shipwrecked_compatible", "Shipwrecked Compatible"), ("hamlet_compatible", "Hamlet Compatible") })
                if (ModInfo.ReadLuaBoolField(lua, pair.Item1)) tags.Add(pair.Item2);
        }
        return tags.Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
    }

}

internal sealed record VerifiedField(string Status, string Detail);

internal sealed class WorkshopVerification
{
    public Dictionary<string, VerifiedField> Fields { get; } = new();
    public string PreviewUrl { get; private set; }
    public int Queries { get; private set; }
    public string Status => Fields.Values.Any(check => check.Status == "mismatch") ? "mismatch"
        : Fields.Values.Any(check => check.Status == "unverified") ? "incomplete" : "verified";
    internal int ExitCode => Status == "verified" ? 0 : Status == "incomplete" ? 6 : 1;
    public string Summary => string.Join("；", Fields.Where(pair => pair.Value.Status is "mismatch" or "unverified")
        .Select(pair => pair.Key + ": " + pair.Value.Detail));
    public string ContentCheckScope => "内容更新使用工坊更新时间与本次版本/标签证据，不比对远端文件字节。";
    internal bool Retryable => Fields.Any(pair => pair.Key != "preview" && pair.Value.Status is "mismatch" or "unverified");

    internal static bool ReadCompleteText(byte[] buffer, out string text)
    {
        text = null;
        if (buffer == null) return false;
        int length = Array.IndexOf(buffer, (byte)0);
        // 紧贴固定缓冲边界的字符串可能截断，不能将其前缀当成完整字段。
        if (length < 0 || length >= buffer.Length - 1) return false;
        try { text = new UTF8Encoding(false, true).GetString(buffer, 0, length); return true; }
        catch (DecoderFallbackException) { return false; }
    }

    internal static WorkshopVerification Evaluate(WorkshopUploadItem expected, ulong id, WorkshopPublishedItem before, WorkshopPublishedItem current)
    {
        var report = new WorkshopVerification();
        void Field(string name, string status, string detail) => report.Fields[name] = new(status, detail);
        foreach (string optional in new[] { "title", "description", "tags", "version", "content_revision", "preview" })
            Field(optional, "not_requested", "本次未要求变更");
        Field("identity", "unverified", "尚未取得游戏与工坊 ID");
        Field("visibility", "unverified", "尚未取得可见性");
        if (expected.UpdateMetadata)
        {
            Field("title", "unverified", "尚未取得完整标题");
            Field("description", "unverified", "尚未取得完整简介");
        }
        if (expected.UpdateTags || expected.UpdateMetadata) Field("tags", "unverified", "尚未取得完整标签");
        if (expected.UpdateVersionMetadata) Field("version", "unverified", "尚未取得版本 metadata");
        if (expected.UpdateContent) Field("content_revision", "unverified", "尚未取得内容版本证据");
        if (expected.UpdatePreview) Field("preview", "unverified", "原生接口仅提供 URL，未核对封面内容；请检查封面，不要因此自动重传");
        if (current == null) { Field("query", "unverified", "未取得物品详情"); return report; }
        report.PreviewUrl = current.PreviewUrl;
        Field("identity", current.PublishedFileId == id && current.AppId == expected.AppId ? "verified" : "mismatch", "游戏与工坊 ID 必须匹配");
        Field("visibility", current.Visibility == expected.Visibility ? "verified" : "mismatch", "可见性必须与提交值一致");
        if (expected.UpdateContent)
        {
            bool fresh = before == null ? current.TimeUpdated != 0 : current.TimeUpdated > before.TimeUpdated;
            Field("content_revision", fresh ? "verified" : "mismatch", "内容更新须有新的工坊更新时间；不代表文件逐字节验证");
        }
        if (expected.UpdateVersionMetadata)
            Field("version", current.Version?.Trim() == expected.Version?.Trim() ? "verified" : "mismatch", "版本 metadata 必须与提交值一致");
        if (expected.UpdateTags || expected.UpdateMetadata)
        {
            if (!current.TagsLoaded) Field("tags", "unverified", "标签没有完整读取");
            else
            {
                var wanted = new HashSet<string>((expected.Tags ?? Array.Empty<string>()).Select(tag => tag.Trim()), StringComparer.OrdinalIgnoreCase);
                var actual = new HashSet<string>((current.Tags ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries), StringComparer.OrdinalIgnoreCase);
                Field("tags", wanted.SetEquals(actual) ? "verified" : "mismatch", "标签集合必须完全相等，不能保留本次要求删除的旧标签");
            }
        }
        if (expected.UpdateMetadata)
        {
            // 未调用本地化更新接口，原生更新针对默认英语项；中文字段只用于列表展示。
            Field("title", !current.TitleEnglishLoaded ? "unverified"
                : string.Equals(current.TitleEnglish, expected.Title, StringComparison.Ordinal) ? "verified" : "mismatch",
                "默认英语标题须完整读回并精确匹配，不能用另一语言的同名标题替代");
            static string Lines(string value) => value?.Replace("\r\n", "\n").Replace('\r', '\n');
            Field("description", !current.DescriptionEnglishLoaded ? "unverified"
                : string.Equals(Lines(current.DescriptionEnglish), Lines(expected.Description ?? ""), StringComparison.Ordinal) ? "verified" : "mismatch",
                "默认英语简介须完整匹配（仅规范化换行）；空简介也是要核对的清空请求");
        }
        return report;
    }

    internal static WorkshopVerification Run(WorkshopUploadItem expected, ulong id, WorkshopPublishedItem before,
        Func<WorkshopPublishedItem> query, Action<string> log, Action wait)
    {
        WorkshopVerification report = null;
        for (int attempt = 1; attempt <= 3; attempt++)
        {
            try { report = Evaluate(expected, id, before, query()); }
            catch (Exception exception)
            {
                report = Evaluate(expected, id, before, null);
                report.Fields["query"] = new("unverified", exception.Message);
            }
            report.Queries = attempt;
            log($"复查 {attempt}/3：{report.Status}" + (report.Summary.Length == 0 ? "" : "；" + report.Summary));
            if (!report.Retryable || attempt == 3) return report;
            wait();
        }
        return report;
    }
}

internal sealed class SubmissionRequest
{
    public string Operation { get; init; }
    public string State { get; set; } = "unknown";
}

/// <summary>工坊发布边界；Steam Cloud 文件准备不等同于发布请求。</summary>
internal sealed class SubmissionProgress
{
    internal string State { get; private set; } = "not_started";
    internal string Operation => requests.LastOrDefault()?.Operation ?? "preparing";
    internal bool? LegacySubmitted => State == "not_started" ? false : State == "unknown" ? null : true;
    internal IReadOnlyList<SubmissionRequest> Requests => requests;
    internal Action Changed;
    private readonly List<SubmissionRequest> requests = new();

    internal ulong Dispatch(string operation, Func<ulong> invoke)
    {
        // 在原生边界前持久化保守状态；此处写回执失败时绝不调用原生发布接口。
        requests.Add(new SubmissionRequest { Operation = operation });
        State = "unknown";
        Changed?.Invoke();
        try
        {
            ulong handle = invoke();
            if (handle is 0 or ulong.MaxValue)
                throw new InvalidOperationException(operation + " 没有返回有效调用句柄；发布结果未知，先回查。");
            requests[^1].State = "request_sent";
            State = "request_sent";
            Changed?.Invoke();
            return handle;
        }
        catch
        {
            MarkUncertain();
            throw;
        }
    }

    internal T Await<T>(Func<T> wait, Func<T, bool> accepted, Action<T> observed = null)
    {
        try
        {
            T result = wait();
            observed?.Invoke(result);
            if (accepted(result)) requests[^1].State = "confirmed";
            else MarkUncertain();
            Changed?.Invoke();
            return result;
        }
        catch
        {
            MarkUncertain();
            throw;
        }
    }

    internal void MarkUncertain()
    {
        if (State is "not_started" or "confirmed") return;
        State = "unknown";
        if (requests.Count > 0 && requests[^1].State != "confirmed") requests[^1].State = "unknown";
        Changed?.Invoke();
    }

    internal void ConfirmVerified()
    {
        if (requests.Count == 0) throw new InvalidOperationException("没有发布请求，不能确认上传。");
        requests[^1].State = "confirmed";
        State = "confirmed";
        Changed?.Invoke();
    }

    internal static string ReadReceiptState(string json)
    {
        try
        {
            using JsonDocument document = JsonDocument.Parse(json);
            JsonElement root = document.RootElement;
            if (root.TryGetProperty("schema", out var schema) && schema.TryGetInt32(out int version) && version >= 2)
            {
                if (version == 2 && root.TryGetProperty("submission_state", out var field) && field.ValueKind == JsonValueKind.String
                    && field.GetString() is "not_started" or "request_sent" or "unknown" or "confirmed") return field.GetString();
                return "unknown";
            }
            if (root.TryGetProperty("status", out var status) && status.ValueKind == JsonValueKind.String
                && status.GetString() == "verified") return "confirmed";
        }
        catch (Exception exception) when (exception is JsonException or InvalidOperationException) { }
        // 旧版本 submitted=false 的写入晚于原生调用，不能证明没有发出请求。
        return "unknown";
    }

    internal static (string Filename, string State) ArchiveReceipt(string path, string attemptId)
    {
        if (!File.Exists(path)) return (null, null);
        byte[] bytes = File.ReadAllBytes(path);
        string filename = Path.GetFileName(path) + ".previous-" + attemptId + ".json";
        string archive = Path.Combine(Path.GetDirectoryName(path), filename);
        using (var stream = new FileStream(archive, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            stream.Write(bytes);
        return (filename, ReadReceiptState(Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF')));
    }
}

internal static class WorkshopTagSafety
{
    internal static string ReadComplete(uint count, Func<uint, string> read)
    {
        var tags = new List<string>();
        for (uint index = 0; index < count; index++)
        {
            string tag = read(index);
            if (string.IsNullOrWhiteSpace(tag)) return null;
            tags.Add(tag.Trim());
        }
        return string.Join(", ", tags.Distinct(StringComparer.OrdinalIgnoreCase));
    }

    internal static string ReadUntruncatedTags(byte[] tags, bool truncated)
    {
        // m_rgchTags 是 1025 字节定长缓冲：Steam 用 m_bTagsTruncated 标记列表被截断；没有 NUL 结尾同样不可信。
        if (truncated || tags == null || tags.Length == 0) return null;
        int length = Array.IndexOf(tags, (byte)0);
        if (length < 0) return null;
        if (length == 0) return "";
        try
        {
            return new UTF8Encoding(false, true).GetString(tags, 0, length);
        }
        catch (DecoderFallbackException) { return null; }
    }

    internal static void MergeRead(WorkshopPublishedItem item, string tags)
    {
        bool conflict = item.TagsLoaded && tags != null && !new HashSet<string>(
            (item.Tags ?? "").Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries),
            StringComparer.OrdinalIgnoreCase).SetEquals(tags.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries));
        if (tags == null || conflict || item.TagsReadFailed)
        {
            item.Tags = null;
            item.TagsLoaded = false;
            item.TagsReadFailed = true;
            return;
        }
        item.Tags = tags;
        item.TagsLoaded = true;
    }

    internal static void RequirePreservedTags(WorkshopPublishedItem before, string[] explicitTags)
    {
        if (before != null && explicitTags == null && !before.TagsLoaded)
            throw new InvalidOperationException("已有 Tags 未完整读取或双语查询不一致；为避免覆盖，请重新查询或显式提供完整 tags 数组。");
    }

    internal static void RequireReplacement(WorkshopUploadItem item)
    {
        if ((item.UpdateMetadata || item.UpdateTags) && (!item.TagsReadyForReplacement || item.Tags == null))
            throw new InvalidOperationException("Tags 没有通过完整性检查，拒绝覆盖工坊标签。");
    }
}
