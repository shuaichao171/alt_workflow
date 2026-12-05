"""资源搜索索引 —— 正则与扫描路径提取自 DST Mod Tool.exe 内嵌 dst-search 模块。

正则源：二进制 0x33f9c00 区域（dst-search/src/prefab.rs 的 regex 字面量）；
路径源：0x3038c00 区域（游戏目录/工坊/DLC 判定字符串）。
"""
import re, zipfile

PATTERNS = {
    "prefab_table": re.compile(rb'[^\s]+\s*=\s*\{(.+)\}'),
    "prefab_assign": re.compile(rb'prefab\s*=\s*"([^"]+)"'),
    "build_assign": re.compile(rb'build\s*=\s*"([^"]+)"'),
    "bank_assign": re.compile(rb'bank\s*=\s*"([^"]+)"'),
    "create_prefab_skin": re.compile(rb'CreatePrefabSkin\("([^"]+)"'),
    "base_prefab": re.compile(rb'base_prefab\s*=\s*"([^"]+)"'),
}

SCAN_PATHS = {
    "dst_game_bundles": ["data/databundles/scripts.zip", "data/databundles/images.zip"],
    "ds_dlc": ["data/DLC0001", "data/DLC0002", "data/DLC0003"],
    "workshop_dst": "workshop/content/322330",
    "dst_content": "content/322330",
    "lang_files": ["scripts/languages/chinese_s.po",
                   "scripts/prefabs/skinprefabs.lua",
                   "scripts/skin_affinity_info.lua",
                   "scripts/screens/redux/scrapbookdata.lua"],
}


def scan_scripts_zip(zip_path):
    """扫描 scripts.zip；任何 Lua 成员读取失败均报错，不返回不完整索引。"""
    found = {"prefab": set(), "build": set(), "bank": set(), "skin": set(),
             "base_prefab": set()}
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            if not member.filename.endswith('.lua'):
                continue
            try:
                # 使用具体条目，避免同名成员被名字查找错误地替换为最后一项。
                src = zf.read(member)
            except Exception as error:
                raise ValueError(f'Cannot read ZIP member {member.filename!r}: {error}') from error
            for m in PATTERNS["prefab_assign"].finditer(src):
                found["prefab"].add(m.group(1).decode('utf-8', 'replace'))
            for m in PATTERNS["build_assign"].finditer(src):
                found["build"].add(m.group(1).decode('utf-8', 'replace'))
            for m in PATTERNS["bank_assign"].finditer(src):
                found["bank"].add(m.group(1).decode('utf-8', 'replace'))
            for m in PATTERNS["create_prefab_skin"].finditer(src):
                found["skin"].add(m.group(1).decode('utf-8', 'replace'))
            for m in PATTERNS["base_prefab"].finditer(src):
                found["base_prefab"].add(m.group(1).decode('utf-8', 'replace'))
    return found


_PO_FIELD = re.compile(r'(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)\s+"((?:[^"\\]|\\.)*)"')
_PO_DIRECTIVE = re.compile(r'(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)(?=\s|$)')


def scan_po(path):
    """提取 UTF-8 PO 的有序名称对；仅支持单行、无转义、非复数条目。

    空译文跳过；不支持的 NAMES 条目明确报错，不拼出截断译文。非 NAMES
    的 header/UI 条目可含多行等内容；无法可靠识别的 context 不作猜测。
    """
    out = []
    fields, issues = {}, []
    last_field, context_line = None, 0
    unreliable_context = False

    def finish_entry():
        if unreliable_context:
            raise ValueError(f'Unsupported or malformed PO context at line {context_line}')
        context = fields.get('msgctxt', '')
        prefix = 'STRINGS.NAMES.'
        if not context.startswith(prefix):
            return
        if not context[len(prefix):]:
            raise ValueError(f'Empty NAMES context at line {context_line}')
        if issues:
            raise ValueError(f'Unsupported or malformed NAMES entry at line {context_line}: {issues[0]}')
        if 'msgstr' not in fields:
            raise ValueError(f'NAMES entry at line {context_line} has no msgstr')
        if fields['msgstr']:
            out.append((context[len(prefix):], fields['msgstr']))

    with open(path, encoding='utf-8-sig') as handle:
        for line_number, raw in enumerate(handle, 1):
            line = raw.strip()
            if line.startswith('#'):
                continue
            directive = _PO_DIRECTIVE.match(line)
            field = directive[1] if directive else None
            # 新 context 总是开始新条目；无 context 的条目由下一个 msgid 分界。
            if (not line or field == 'msgctxt' or
                    (field == 'msgid' and ('msgid' in fields or 'msgstr' in fields))):
                finish_entry()
                fields, issues = {}, []
                last_field, context_line = None, 0
                unreliable_context = False
                if not line:
                    continue
            match = _PO_FIELD.fullmatch(line)
            if match:
                field, value = match.groups()
                if field == 'msgctxt':
                    context_line = line_number
                    unreliable_context = '\\' in value
                if field in fields:
                    issues.append(f'duplicate {field}')
                if field == 'msgid_plural' or field.startswith('msgstr['):
                    issues.append('plural forms are not supported')
                if '\\' in value:
                    issues.append(f'escaped {field} is not supported')
                fields[field] = value
                last_field = field
            else:
                if re.match(r'msgctxt\b', line) or (line.startswith('"') and last_field == 'msgctxt'):
                    unreliable_context = True
                    context_line = context_line or line_number
                issues.append(f'multiline or unrecognized field at line {line_number}')
    finish_entry()
    return out
