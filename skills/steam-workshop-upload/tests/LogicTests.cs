using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;
using KleiWorkshopUploader;

internal static class LogicTests
{
    private static int checks;
    private static string workspace;

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
        checks++;
    }

    private static void Reject(Action action, string message, string expectedMessage = null)
    {
        try { action(); }
        catch (Exception exception)
        {
            if (expectedMessage != null && !exception.Message.Contains(expectedMessage))
                throw new Exception("Unexpected rejection: " + exception.Message, exception);
            checks++;
            return;
        }
        throw new Exception(message);
    }

    private static SubmissionProgress Progress(out string receipt)
    {
        string path = Path.Combine(workspace, Guid.NewGuid().ToString("N") + ".json");
        var progress = new SubmissionProgress();
        progress.Changed = () => JobContext.WriteJson(path, new
        {
            Schema = 2, SubmissionState = progress.State, Submitted = progress.LegacySubmitted,
            Requests = progress.Requests
        });
        receipt = path;
        return progress;
    }

    private static void Tags()
    {
        int reads = 0;
        string complete = WorkshopTagSafety.ReadComplete(3, index => { reads++; return new[] { "item", "Version:2", "ITEM" }[index]; });
        Check(reads == 3 && complete == "item, Version:2", "All indexes must be read before deduplicating complete tags");
        Check(WorkshopTagSafety.ReadComplete(3, index => index == 1 ? null : "item") == null, "Partial reads must not return partial tags");
        Check(WorkshopTagSafety.ReadComplete(1, _ => " ") == null, "Empty native tag is not a complete successful read");
        Check(WorkshopTagSafety.ReadComplete(0, _ => throw new Exception()) == "", "Zero tags is a valid complete empty set");
        var item = new WorkshopPublishedItem();
        WorkshopTagSafety.MergeRead(item, "item, version:2");
        WorkshopTagSafety.MergeRead(item, "VERSION:2,item");
        Check(item.TagsLoaded, "Equivalent complete language reads should merge");
        WorkshopTagSafety.MergeRead(item, null);
        Check(!item.TagsLoaded && item.Tags == null, "One failed read must invalidate the aggregate");
        WorkshopTagSafety.MergeRead(item, "item, version:2");
        Check(!item.TagsLoaded, "A later language read cannot hide this query's failure");
        var conflicting = new WorkshopPublishedItem();
        WorkshopTagSafety.MergeRead(conflicting, "item");
        WorkshopTagSafety.MergeRead(conflicting, "item, character");
        Check(!conflicting.TagsLoaded, "Conflicting complete queries must stop implicit replacement");
        var empty = new WorkshopPublishedItem();
        WorkshopTagSafety.MergeRead(empty, "");
        Check(empty.TagsLoaded && empty.Tags == "", "Explicitly read empty set must be distinguishable from unknown");
        Reject(() => WorkshopTagSafety.RequirePreservedTags(item, null), "Incomplete existing tags must block preservation");
        WorkshopTagSafety.RequirePreservedTags(item, new[] { "user supplied complete list" });
        WorkshopTagSafety.RequirePreservedTags(empty, null);
        var uploader = new SteamworksWorkshopUploader(workspace);
        Reject(() => uploader.Upload(new WorkshopUploadItem { UpdateTags = true, Tags = new[] { "partial" } }, _ => { }),
               "Core upload must refuse tags without a completeness gate before touching Steam", "Tags 没有通过");
        Check(uploader.Submission.State == "not_started", "Tag rejection must happen before a publishing request");
        WorkshopTagSafety.RequireReplacement(new WorkshopUploadItem { UpdateTags = true, Tags = Array.Empty<string>(), TagsReadyForReplacement = true });
    }

    private static void Requests()
    {
        var untouched = new SubmissionProgress();
        untouched.MarkUncertain();
        Check(untouched.State == "not_started" && untouched.LegacySubmitted == false, "Preparation failure has no publication attempt");
        foreach (string operation in new[] { "CreateItem", "SubmitItemUpdate", "PublishWorkshopFile", "CommitPublishedFileUpdate" })
        {
            var progress = Progress(out string path);
            int calls = 0;
            progress.Dispatch(operation, () =>
            {
                calls++;
                Check(SubmissionProgress.ReadReceiptState(File.ReadAllText(path)) == "unknown", operation + " must persist before invocation");
                return 42;
            });
            Check(calls == 1 && progress.State == "request_sent" && progress.LegacySubmitted == true, operation + " was dispatched exactly once");
            Reject(() => progress.Await<int>(() => throw new TimeoutException("synthetic timeout"), _ => true), "Timeout must propagate");
            Check(progress.State == "unknown" && progress.LegacySubmitted == null, "Timeout cannot become submitted=false");
            using var receipt = JsonDocument.Parse(File.ReadAllText(path));
            Check(receipt.RootElement.GetProperty("submitted").ValueKind == JsonValueKind.Null, "Unknown must serialize as null, not false");
            Check(progress.Requests.Single().State == "unknown", "Timed-out request keeps uncertainty");
        }

        foreach (ulong invalid in new[] { 0UL, ulong.MaxValue })
        {
            var progress = Progress(out _);
            Reject(() => progress.Dispatch("SubmitItemUpdate", () => invalid), "Invalid call handle must fail");
            Check(progress.State == "unknown", "Invalid native call handle is conservatively unknown");
        }
        var nativeFailure = Progress(out _);
        Reject(() => nativeFailure.Dispatch("PublishWorkshopFile", () => throw new InvalidOperationException("synthetic invocation failure")), "Native exception must propagate");
        Check(nativeFailure.State == "unknown", "Native invocation exception cannot claim not_started");

        var persistenceFailure = new SubmissionProgress();
        int invocations = 0;
        persistenceFailure.Changed = () => throw new IOException("synthetic receipt failure");
        Reject(() => persistenceFailure.Dispatch("CreateItem", () => { invocations++; return 1; }), "Receipt failure must stop dispatch");
        Check(invocations == 0, "Never call native publication if pre-call receipt cannot be saved");

        var refused = Progress(out _);
        refused.Dispatch("CommitPublishedFileUpdate", () => 1);
        refused.Await(() => 9, result => result == 1);
        Check(refused.State == "unknown", "Non-OK callback is not proof of no submission");

        var dsCallback = Progress(out _);
        dsCallback.Dispatch("CommitPublishedFileUpdate", () => 1);
        Reject(() => dsCallback.Await<int>(() => throw new InvalidOperationException("callback read failed"), _ => true), "Callback exception must propagate");
        Check(dsCallback.State == "unknown", "DS callback fallback must retain unknown until readback");
        dsCallback.ConfirmVerified();
        Check(dsCallback.State == "confirmed" && dsCallback.Requests[^1].State == "confirmed", "Successful current readback can resolve DS callback uncertainty");
        dsCallback.MarkUncertain();
        Check(dsCallback.State == "confirmed", "A later local logging failure cannot erase a completed readback");

        var acknowledged = Progress(out _);
        acknowledged.Dispatch("SubmitItemUpdate", () => 1);
        acknowledged.Await(() => true, value => value);
        Check(acknowledged.State == "request_sent" && acknowledged.Requests[0].State == "confirmed", "Callback acceptance alone is not final verification or legal agreement resolution");

        var create = Progress(out _);
        ulong knownId = 0;
        create.Dispatch("CreateItem", () => 1);
        create.Await(() => 777UL, id => id != 0, id => knownId = id);
        create.Dispatch("SubmitItemUpdate", () => 2);
        Reject(() => create.Await<int>(() => throw new TimeoutException(), _ => true), "Second creation stage timeout must propagate");
        Check(knownId == 777 && create.Requests.Count == 2 && create.Requests[0].State == "confirmed"
              && create.Requests[1].State == "unknown" && create.State == "unknown", "Created ID and acknowledged creation survive content-submit failure");
        var partialCreate = Progress(out _);
        partialCreate.Dispatch("PublishWorkshopFile", () => 1);
        partialCreate.Await(() => 888UL, _ => false, id => knownId = id);
        Check(knownId == 888 && partialCreate.State == "unknown", "Preserve returned ID even if create callback is non-OK");
    }

    private static void LegacyReceipts()
    {
        foreach (string json in new[] { "{\"submitted\":false}", "{\"submitted\":true}",
                     "{\"status\":\"failed_or_uncertain\",\"submitted\":false}", "[]", "{broken",
                     "{\"schema\":3,\"submission_state\":\"not_started\"}",
                     "{\"schema\":2,\"submission_state\":\"typo\",\"status\":\"verified\"}" })
            Check(SubmissionProgress.ReadReceiptState(json) == "unknown", "Old/malformed receipts cannot prove no request: " + json);
        Check(SubmissionProgress.ReadReceiptState("{\"status\":\"verified\"}") == "confirmed", "Old verified receipt remains confirmed under its original verification scope");
        Check(SubmissionProgress.ReadReceiptState("{\"schema\":2,\"submission_state\":\"not_started\",\"submitted\":false}") == "not_started", "New schema can explicitly prove pre-publication stop");
        string path = Path.Combine(workspace, "legacy.result.json");
        byte[] original = System.Text.Encoding.UTF8.GetBytes("{\"status\":\"failed_or_uncertain\",\"submitted\":false}");
        File.WriteAllBytes(path, original);
        var previous = SubmissionProgress.ArchiveReceipt(path, "synthetic-attempt");
        Check(previous.State == "unknown", "New attempt must preserve the previous unknown state");
        Check(File.ReadAllBytes(Path.Combine(workspace, previous.Filename)).SequenceEqual(original), "Archive must preserve the original receipt bytes");
        Reject(() => SubmissionProgress.ArchiveReceipt(path, "synthetic-attempt"), "Archive must never overwrite an existing attempt");
        Check(File.ReadAllBytes(path).SequenceEqual(original), "Archiving must not alter the current receipt");
    }

    public static int Main(string[] args)
    {
        // 此测试宿主即使误入上传路径，也不能加载 steam_api.dll 或执行任何原生调用。
        NativeLibrary.SetDllImportResolver(typeof(Program).Assembly, (_, _, _) =>
            throw new InvalidOperationException("OFFLINE_TEST: native library loading is forbidden"));
        if (args.Length == 0 || args[0] != "--logic-tests")
            return (int)typeof(Program).GetMethod("Main", BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, new object[] { args });
        workspace = Path.Combine(Path.GetFullPath(args[1]), "logic-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(workspace);
        Tags();
        Requests();
        LegacyReceipts();
        Console.WriteLine($"PASS: {checks} offline upload/tag invariants; native DLL calls disabled.");
        return 0;
    }
}
