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
            Verify(uploader, item, resultingId, before, UploadLog);
            submission.ConfirmVerified(); // 仅代表现有 Verify 条件通过，不扩大其字段覆盖范围。
            phase = "verified";
            Save("verified");
            UploadLog("上传并复查成功，工坊 ID=" + resultingId);
            try
            {
                // 绑定标记：点开头文件，不进入上传内容；后续上传可用 target_source=marker 直连。
                context.WriteTargetMarker(resultingId, before?.Title ?? (job.UpdateMetadata ? job.Title : ""), plan.Version);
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

    private static void Verify(SteamworksWorkshopUploader uploader, WorkshopUploadItem expected, ulong id, WorkshopPublishedItem before, Action<string> log)
    {
        string reason = "工坊尚未返回新状态";
        for (int attempt = 1; attempt <= 3; attempt++)
        {
            try
            {
                WorkshopPublishedItem current = uploader.GetPublishedItem(expected.AppId, id, log);
                if (current == null) reason = "未找到物品";
                else if (before != null && current.TimeUpdated <= before.TimeUpdated) reason = "工坊更新时间尚未推进";
                else if ((expected.UpdateVersionMetadata || expected.UpdateTags && expected.Tags?.Any(t => t.StartsWith("version:")) == true) && current.Version?.Trim() != expected.Version?.Trim()) reason = "工坊版本尚未同步";
                else if (current.Visibility != expected.Visibility) reason = "可见性尚未同步";
                else if (expected.UpdateTags && (!current.TagsLoaded || !expected.Tags.All(t => (current.Tags ?? "").Split(',', StringSplitOptions.TrimEntries).Contains(t, StringComparer.OrdinalIgnoreCase)))) reason = "Tags 尚未同步";
                else { log("二次检查通过：更新时间=" + current.TimeUpdated + "，版本=" + current.Version); return; }
            }
            catch (Exception exception) { reason = exception.Message; }
            log($"复查 {attempt}/3：{reason}");
            if (attempt < 3) Thread.Sleep(5000);
        }
        throw new InvalidOperationException("上传已返回，但未能确认生效：" + reason + "。先 inspect/检查工坊，不要自动重复提交。");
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
