// Replaces the literal reader extracted from KleiWorkshopUploader v2.8 (MulanPSL-2.0).
// This scans Lua syntax and never executes the mod.
using System.Text;

namespace KleiWorkshopUploader;

internal sealed record LuaFieldValue(string Kind, string Value = "", string Reason = "")
{
    internal string StringOrEmpty(string field) => Kind switch
    {
        "missing" => "",
        "string" => Value,
        _ => throw new ArgumentException($"{field} 无法静态确定为顶层字符串字面量（{Reason}）；请核实实际值后在任务中显式填写。")
    };
}

internal static class ModInfo
{
    private static readonly HashSet<string> Keywords = new("and break do else elseif end false for function goto if in local nil not or repeat return then true until while".Split(' '));
    private sealed record Token(string Kind, string Text, string Value = null);
    private sealed class Scope(string kind, bool header = false)
    {
        internal readonly string Kind = kind;
        internal bool Header = header;
        internal readonly HashSet<string> Locals = new(StringComparer.Ordinal);
    }

    internal static string ReadLuaField(string lua, string field) => InspectField(lua, field).StringOrEmpty(field);

    internal static bool ReadLuaBoolField(string lua, string field)
    {
        LuaFieldValue value = InspectField(lua, field);
        if (value.Kind == "missing") return false;
        if (value.Kind == "bool") return value.Value == "true";
        throw new ArgumentException($"{field} 无法静态确定为顶层 true/false（{value.Reason}）；为避免错误增删兼容标签，请改为明确的布尔字面量后重新 plan。");
    }

    internal static LuaFieldValue InspectField(string lua, string field)
    {
        List<Token> tokens = Lex(lua ?? "");
        var scopes = new List<Scope> { new("chunk") };
        var delimiters = new Stack<string>();
        LuaFieldValue result = new("missing");
        bool earlyExit = false;
        string Text(int index) => index >= 0 && index < tokens.Count ? tokens[index].Text : "";
        bool InFunction() => scopes.Any(scope => scope.Kind == "function");
        bool Local(string name) => scopes.Any(scope => scope.Locals.Contains(name));
        LuaFieldValue Unknown(string why) => new("unknown", Reason: why);

        for (int i = 0; i < tokens.Count; i++)
        {
            Token token = tokens[i];
            string text = token.Text;
            if (!InFunction() && text is "return" or "goto")
            {
                earlyExit = true;
                result = Unknown("return/goto 可能跳过后续赋值");
            }
            bool callArguments = Text(i + 1) is "(" or "{" || i + 1 < tokens.Count && tokens[i + 1].Kind == "string";
            if (!InFunction() && callArguments &&
                (token.Kind == "identifier" && !Keywords.Contains(text) || token.Kind == "symbol" && text is ")" or "]"))
                result = Unknown("执行中的函数调用可能修改字段；调用后需重新明确赋值");
            if (token.Kind == "identifier")
            {
                if (text == "local")
                {
                    int name = i + 1;
                    if (Text(name) == "function") name++;
                    while (name < tokens.Count && tokens[name].Kind == "identifier")
                    {
                        scopes[^1].Locals.Add(Text(name));
                        if (Text(name + 1) != ",") break;
                        name += 2;
                    }
                }
                else if (text == "function")
                {
                    if (!InFunction() && delimiters.Count == 0 && Text(i + 1) == field && Text(i + 2) == "(" && !Local(field))
                        result = Unknown("函数定义覆盖字段");
                    scopes.Add(new("function"));
                }
                else if (text is "if" or "while" or "for")
                {
                    var scope = new Scope(text, true);
                    if (text == "for")
                    {
                        for (int name = i + 1; name < tokens.Count && tokens[name].Kind == "identifier"; name += 2)
                        {
                            scope.Locals.Add(Text(name));
                            if (Text(name + 1) != ",") break;
                        }
                    }
                    scopes.Add(scope);
                }
                else if (text == "repeat") scopes.Add(new("repeat"));
                else if (text == "then" && scopes[^1].Kind == "if") scopes[^1].Header = false;
                else if (text is "else" or "elseif")
                {
                    if (scopes[^1].Kind != "if") throw new ArgumentException("modinfo.lua 控制块不完整，无法静态读取。");
                    scopes[^1].Locals.Clear();
                    scopes[^1].Header = text == "elseif";
                }
                else if (text == "do")
                {
                    if (scopes[^1].Header && (scopes[^1].Kind is "for" or "while")) scopes[^1].Header = false;
                    else scopes.Add(new("do"));
                }
                else if (text is "end" or "until")
                {
                    if (scopes.Count == 1 || (text == "until") != (scopes[^1].Kind == "repeat"))
                        throw new ArgumentException("modinfo.lua 控制块不完整，无法静态读取。");
                    scopes.RemoveAt(scopes.Count - 1);
                }

                if (!InFunction() && delimiters.Count == 0 && !scopes[^1].Header)
                {
                    // _G/_ENV 间接写入不是支持的字面量赋值，不能继续使用此前的旧值。
                    if ((text is "_G" or "_ENV") &&
                        ((Text(i + 1) == "." && Text(i + 2) == field && Text(i + 3) == "=") ||
                         (Text(i + 1) == "[" && i + 2 < tokens.Count && tokens[i + 2].Kind == "string"
                          && tokens[i + 2].Value == field && Text(i + 3) == "]" && Text(i + 4) == "=")))
                        result = Unknown("间接全局赋值");
                    if ((text is "_G" or "_ENV") && Text(i + 1) == "[")
                    {
                        int depth = 1, end = i + 2;
                        for (; end < tokens.Count && depth != 0; end++)
                            if (tokens[end].Kind == "symbol")
                            {
                                if (Text(end) == "[") depth++;
                                else if (Text(end) == "]") depth--;
                            }
                        bool knownOtherKey = end == i + 4 && tokens[i + 2].Kind == "string"
                            && tokens[i + 2].Value != null && tokens[i + 2].Value != field;
                        if (depth == 0 && Text(end) == "=" && !knownOtherKey) result = Unknown("动态全局下标赋值");
                    }
                    if (text != field || Local(field) || Text(i - 1) is "." or ":") continue;
                    int equals = i + 1;
                    while (Text(equals) == "," && equals + 1 < tokens.Count && tokens[equals + 1].Kind == "identifier") equals += 2;
                    if (Text(equals) != "=") continue;
                    if (earlyExit) { result = Unknown("return/goto 可能跳过本次赋值"); continue; }
                    if (scopes.Count != 1) { result = Unknown("控制流中的赋值"); continue; }
                    if (equals != i + 1 || Text(i - 1) == ",") { result = Unknown("多变量赋值"); continue; }
                    int valueIndex = equals + 1;
                    if (valueIndex >= tokens.Count || !LiteralEndsAt(tokens, valueIndex + 1))
                    { result = Unknown("拼接、运算或其他动态表达式"); continue; }
                    Token value = tokens[valueIndex];
                    result = value.Kind == "string" && value.Value != null ? new("string", value.Value)
                        : value.Kind == "identifier" && (value.Text is "true" or "false") ? new("bool", value.Text)
                        : Unknown("不是支持的单个字面量");
                }
            }
            if (token.Kind != "symbol") continue;
            if (text is "(" or "[" or "{") delimiters.Push(text);
            else if (text is ")" or "]" or "}")
            {
                string expected = text == ")" ? "(" : text == "]" ? "[" : "{";
                if (delimiters.Count == 0 || delimiters.Pop() != expected)
                    throw new ArgumentException("modinfo.lua 括号不匹配，无法静态读取。");
            }
        }
        if (scopes.Count != 1 || delimiters.Count != 0) throw new ArgumentException("modinfo.lua 存在未关闭的块或括号。");
        return result;
    }

    private static bool LiteralEndsAt(List<Token> tokens, int next)
    {
        if (next == tokens.Count) return true;
        Token token = tokens[next];
        if (token.Text is ";" or "local" or "function" or "if" or "for" or "while" or "repeat" or "do"
            or "end" or "else" or "elseif" or "until" or "return" or "break" or "goto") return true;
        // 下一条赋值/调用可不写分号；and/or、..、索引或算术仍属于当前表达式。
        return token.Kind == "identifier" && next + 1 < tokens.Count
            && tokens[next + 1].Text is "=" or "," or "(" or "{";
    }

    private static List<Token> Lex(string lua)
    {
        var result = new List<Token>();
        int i = 0;
        while (i < lua.Length)
        {
            char c = lua[i];
            if (char.IsWhiteSpace(c)) { i++; continue; }
            if (c == '-' && i + 1 < lua.Length && lua[i + 1] == '-')
            {
                i += 2;
                if (LongOpen(lua, i, out int eq)) ReadLong(lua, ref i, eq);
                else while (i < lua.Length && lua[i] is not ('\r' or '\n')) i++;
                continue;
            }
            if (c is '\'' or '"') { result.Add(new("string", "<string>", ReadQuoted(lua, ref i))); continue; }
            if (LongOpen(lua, i, out int equals))
            { result.Add(new("string", "<string>", ReadLong(lua, ref i, equals))); continue; }
            if (char.IsLetter(c) || c == '_')
            {
                int start = i++;
                while (i < lua.Length && (char.IsLetterOrDigit(lua[i]) || lua[i] == '_')) i++;
                result.Add(new("identifier", lua[start..i]));
                continue;
            }
            if (char.IsDigit(c))
            {
                int start = i++;
                while (i < lua.Length && (char.IsLetterOrDigit(lua[i]) || lua[i] == '.')) i++;
                result.Add(new("number", lua[start..i]));
                continue;
            }
            string symbol = i + 1 < lua.Length ? lua.Substring(i, 2) : c.ToString();
            if (symbol is ".." or "==" or "~=" or "<=" or ">=" or "::" or "//" or "<<" or ">>") i += 2;
            else { symbol = c.ToString(); i++; }
            result.Add(new("symbol", symbol));
        }
        return result;
    }

    private static bool LongOpen(string lua, int start, out int equals)
    {
        equals = 0;
        if (start >= lua.Length || lua[start] != '[') return false;
        int i = start + 1;
        while (i < lua.Length && lua[i] == '=') { equals++; i++; }
        return i < lua.Length && lua[i] == '[';
    }

    private static string ReadLong(string lua, ref int i, int equals)
    {
        int start = i + equals + 2;
        string close = "]" + new string('=', equals) + "]";
        int end = lua.IndexOf(close, start, StringComparison.Ordinal);
        if (end < 0) throw new ArgumentException("modinfo.lua 长字符串/注释未关闭。");
        i = end + close.Length;
        string value = lua[start..end].Replace("\r\n", "\n").Replace('\r', '\n');
        return value.StartsWith('\n') ? value[1..] : value;
    }

    private static string ReadQuoted(string lua, ref int i)
    {
        char quote = lua[i++];
        var bytes = new List<byte>();
        bool supported = true;
        while (i < lua.Length)
        {
            char c = lua[i++];
            if (c == quote)
            {
                try { return supported ? new UTF8Encoding(false, true).GetString(bytes.ToArray()) : null; }
                catch (DecoderFallbackException) { return null; }
            }
            if (c is '\r' or '\n') throw new ArgumentException("modinfo.lua 短字符串包含未转义换行。");
            if (c != '\\')
            {
                int start = i - 1;
                while (i < lua.Length && lua[i] != quote && lua[i] is not ('\\' or '\r' or '\n')) i++;
                bytes.AddRange(Encoding.UTF8.GetBytes(lua[start..i]));
                continue;
            }
            if (i == lua.Length) break;
            c = lua[i++];
            string codes = "abfnrtv\\\"'";
            string values = "\a\b\f\n\r\t\v\\\"'";
            int escape = codes.IndexOf(c);
            if (escape >= 0) { bytes.Add((byte)values[escape]); continue; }
            if (c is '\n' or '\r')
            {
                if (c == '\r' && i < lua.Length && lua[i] == '\n') i++;
                bytes.Add(10);
            }
            else if (c >= '0' && c <= '9')
            {
                int number = c - '0', count = 1;
                while (count < 3 && i < lua.Length && lua[i] is >= '0' and <= '9') { number = number * 10 + lua[i++] - '0'; count++; }
                if (number > 255) supported = false;
                else bytes.Add((byte)number);
            }
            else supported = false; // 不猜测其它 Lua 版本的转义含义。
        }
        throw new ArgumentException("modinfo.lua 短字符串未关闭。");
    }
}
