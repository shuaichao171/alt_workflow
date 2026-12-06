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
        byte[] detailTags = new byte[1025];
        System.Text.Encoding.UTF8.GetBytes("item, version:2").CopyTo(detailTags, 0);
        Check(WorkshopTagSafety.ReadUntruncatedTags(detailTags, false) == "item, version:2", "Untruncated detail tags are a complete read when the DLL lacks the per-tag API");
        Check(WorkshopTagSafety.ReadUntruncatedTags(detailTags, true) == null, "Steam-reported truncation must keep tags unknown");
        Check(WorkshopTagSafety.ReadUntruncatedTags(Enumerable.Repeat((byte)0x61, 1025).ToArray(), false) == null, "Detail tag buffer without NUL must stay unknown");
        Check(WorkshopTagSafety.ReadUntruncatedTags(new byte[1025], false) == "", "Empty untruncated detail buffer is a complete empty set");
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

    private static void LuaFields()
    {
        Check(ModInfo.ReadLuaField("function helper() version='inside' end\nversion='1.2'", "version") == "1.2", "Function bodies cannot supply the top-level version");
        Check(ModInfo.ReadLuaField("if false then version='inactive' end\nversion='1.2'", "version") == "1.2", "Later unconditional literal establishes the version");
        Check(ModInfo.ReadLuaField("configuration_options={{version='nested', fn=function() version='body' end}}\nversion='1.2'", "version") == "1.2", "Tables and anonymous functions are not chunk assignments");
        Check(ModInfo.ReadLuaField("version='1'; version='2'", "version") == "2", "Last unconditional assignment wins");
        Check(ModInfo.ReadLuaField("version='global'; local version='local'; version='other'", "version") == "global", "Local shadowing must not replace global metadata");
        Check(ModInfo.ReadLuaField("local version='local'", "version") == "", "A local-only version is not global metadata");
        Check(ModInfo.ReadLuaField("version='1'; for version=1,2 do local x=version end", "version") == "1", "Numeric loop variables are local");
        Check(ModInfo.ReadLuaField("--[=[version='comment' if then end]=]\nversion=[=[\n1.2]=]", "version") == "1.2", "Long comments/strings preserve Lua's leading-newline rule");
        Check(ModInfo.ReadLuaField("version='1\\\\n'", "version") == "1\\n", "Backslash escapes must not be decoded twice");
        Check(ModInfo.ReadLuaField("version='\\049.\\050'", "version") == "1.2", "Decimal byte escapes must decode in order");
        foreach (string lua in new[] {
            "version='1.' .. minor", "version='1'\n.. '2'", "version = make_version()", "version = ('1')",
            "version = '1' or '2'", "version='1'; if condition then version='2' end",
            "while condition do version='2' end", "for i=1,2 do version='2' end", "repeat version='2' until true",
            "version='1'; function update() version='2' end; update()", "version='1'; update()",
            "version='1'; obj:change()", "version='1'; obj['change']()", "version='1'; (function() version='2' end)()",
            "version='1'; options={make_option()}", "version='1'; do return end; version='2'",
            "version='1'; if condition then return end; version='2'", "version='1'; goto done; version='2'; ::done::",
            "version='1'; local key='version'; _G[key]='2'", "version='1'; _ENV.version='2'",
            "version,other='1','x'", "version='\\q'"
        }) Check(ModInfo.InspectField(lua, "version").Kind == "unknown", "Dynamic metadata must remain unknown: " + lua);
        Check(ModInfo.ReadLuaField("prepare(); version='literal-after-call'", "version") == "literal-after-call", "A following literal can reestablish a value after a call");
        Check(ModInfo.ReadLuaBoolField("reign_of_giants_compatible = true", "reign_of_giants_compatible"), "Ordinary compatibility literal must remain supported");
        Check(!ModInfo.ReadLuaBoolField("reign_of_giants_compatible = false", "reign_of_giants_compatible"), "Explicit false remains false");
        Check(!ModInfo.ReadLuaBoolField("function helper() reign_of_giants_compatible=true end", "reign_of_giants_compatible"), "Unexecuted function-body compatibility is not global");
        Reject(() => ModInfo.ReadLuaBoolField("reign_of_giants_compatible=true and feature", "reign_of_giants_compatible"), "Dynamic bool must not silently become true or false");
        Reject(() => ModInfo.ReadLuaField("version='1' .. other", "version"), "String accessor must not return a truncated prefix");
        Reject(() => ModInfo.ReadLuaField("function f() version='x'", "version"), "Malformed blocks cannot produce a confident value");
    }

    private static void Verification()
    {
        WorkshopUploadItem Expected() => new()
        {
            AppId = 322330, PublishedFileId = 7, Visibility = 2, Version = "2",
            Title = "New title", Description = "line1\r\nline2", Tags = new[] { "item", "version:2" },
            UpdateMetadata = true, UpdateTags = true, UpdateContent = true, UpdateVersionMetadata = true
        };
        WorkshopPublishedItem Current() => new()
        {
            AppId = 322330, PublishedFileId = 7, Visibility = 2, Version = "2", TimeUpdated = 11,
            Title = "另一个语言显示名", TitleEnglish = "New title", DescriptionEnglish = "line1\nline2",
            TitleEnglishLoaded = true, DescriptionEnglishLoaded = true, Tags = "version:2, item", TagsLoaded = true,
            PreviewUrl = "https://example.invalid/old-preview.png"
        };
        var before = new WorkshopPublishedItem { TimeUpdated = 10 };
        WorkshopVerification Compare(WorkshopUploadItem expected, WorkshopPublishedItem current) => WorkshopVerification.Evaluate(expected, 7, before, current);
        Check(Compare(Expected(), Current()).Status == "verified", "Complete requested fields must pass regardless of display-language fallback");
        var current = Current(); current.TitleEnglish = "Old title"; current.Title = "New title";
        Check(Compare(Expected(), current).Fields["title"].Status == "mismatch", "A matching Chinese/display title cannot mask unchanged English metadata");
        current = Current(); current.DescriptionEnglish = "old description";
        Check(Compare(Expected(), current).Status == "mismatch", "Changed description must be verified");
        var expected = Expected(); expected.Description = ""; current = Current(); current.DescriptionEnglish = ""; current.Description = "中文简介";
        Check(Compare(expected, current).Status == "verified", "Explicitly cleared English description must not be replaced by another language");
        current.DescriptionEnglishLoaded = false;
        Check(Compare(expected, current).Fields["description"].Status == "unverified", "Missing description evidence is not a verified empty value");
        current = Current(); current.TitleEnglish = "new title";
        Check(Compare(Expected(), current).Fields["title"].Status == "mismatch", "Titles are compared exactly, including case");
        current = Current(); current.DescriptionEnglish += " ";
        Check(Compare(Expected(), current).Fields["description"].Status == "mismatch", "Description comparison must preserve meaningful whitespace");
        current = Current(); current.Tags += ", deleted-tag";
        Check(Compare(Expected(), current).Fields["tags"].Status == "mismatch", "Extra old tags must fail deletion verification");
        expected = Expected(); expected.Tags = Array.Empty<string>(); current = Current(); current.Tags = "";
        Check(Compare(expected, current).Fields["tags"].Status == "verified", "A complete empty tag set verifies an explicit clearing request");
        current.TagsLoaded = false;
        Check(Compare(expected, current).Fields["tags"].Status == "unverified", "Incomplete tag reads must not verify replacements");
        expected = Expected(); expected.UpdateContent = false; current = Current(); current.TimeUpdated = before.TimeUpdated;
        Check(Compare(expected, current).Status == "verified", "Metadata-only updates use exact fields, not an unreliable timestamp advance");
        expected.UpdateMetadata = false; expected.UpdateVersionMetadata = false; expected.Tags = new[] { "version:99" };
        current.Tags = "version:99"; current.Version = "older metadata"; current.TitleEnglish = "unrelated";
        Check(Compare(expected, current).Status == "verified", "Tag-only edits must not require unrelated metadata to change");
        expected = Expected(); expected.UpdatePreview = true; current = Current();
        var incomplete = Compare(expected, current);
        Check(incomplete.Status == "incomplete" && incomplete.ExitCode == 6 && incomplete.Fields["preview"].Status == "unverified", "A preview URL cannot prove preview content and must not become overall success");
        current.PreviewUrl = "https://example.invalid/new-url.png";
        Check(Compare(expected, current).Status == "incomplete", "Even a changed URL is not byte/visual proof");
        int calls = 0, waits = 0;
        var preview = WorkshopVerification.Run(expected, 7, before, () => { calls++; return Current(); }, _ => { }, () => waits++);
        Check(calls == 1 && waits == 0 && preview.ExitCode == 6, "Unsupported preview verification should not repeatedly query or resubmit");
        calls = waits = 0;
        var eventual = WorkshopVerification.Run(Expected(), 7, before, () =>
        {
            calls++; var item = Current(); if (calls == 1) item.Tags += ", old-tag"; return item;
        }, _ => { }, () => waits++);
        Check(eventual.Status == "verified" && calls == 2 && waits == 1, "Read-only retry may resolve delayed metadata");
        calls = waits = 0;
        var unavailable = WorkshopVerification.Run(Expected(), 7, before, () => { calls++; throw new IOException("synthetic query failure"); }, _ => { }, () => waits++);
        Check(unavailable.Status == "incomplete" && calls == 3 && waits == 2, "Failed queries must retain explicit unverified fields");
        Check(unavailable.Fields["title"].Status == "unverified", "Requested but unread title cannot be labeled not_requested");
        Check(WorkshopVerification.ReadCompleteText(new byte[] { 0, 0 }, out string empty) && empty == "", "A complete empty native field is readable");
        Check(!WorkshopVerification.ReadCompleteText(new byte[] { 65, 0 }, out _), "Buffer-boundary text is potentially truncated");
        Check(!WorkshopVerification.ReadCompleteText(new byte[] { 0xC3, 0x28, 0, 0 }, out _), "Invalid UTF-8 cannot be verified as complete metadata");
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
        LuaFields();
        Verification();
        Console.WriteLine($"PASS: {checks} offline workshop invariants; native DLL calls disabled.");
        return 0;
    }
}
