"""Make the human index and provenance catalog after extraction and independent audit."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', required=True, type=Path)
    args = parser.parse_args()
    root = args.library.resolve()
    plan = json.loads((root/'roster_plan.json').read_text(encoding='utf-8'))
    extraction = json.loads((root/'extraction_report.json').read_text(encoding='utf-8'))
    audit_summary = json.loads((root/'audit_summary.json').read_text(encoding='utf-8'))
    if extraction['failures'] or extraction['exported_builds'] != plan['counts']['builds']:
        raise ValueError('Library extraction is incomplete')
    if not audit_summary['passed'] or audit_summary['counts']['build_count'] != plan['counts']['builds']:
        raise ValueError('Independent reference audit is incomplete or failed')
    entries = []
    for item in plan['builds']:
        build = root/'builds'/item['name']
        audit = json.loads((build/'_reference_audit.json').read_text(encoding='utf-8'))
        if not audit['passed']:
            raise ValueError('A build did not pass independent audit')
        entries.append({**item, 'directory':build.relative_to(root).as_posix(),
                        'scml':(build/(item['name']+'.scml')).relative_to(root).as_posix(),
                        'contact_sheet':(build/'_contact_sheet.png').relative_to(root).as_posix(),
                        'audit':audit})
    catalog = dict(schema_version=1, registered_on='2026-12-04', scope=plan['scope'],
                   source_snapshot=plan['source_snapshot'], characters=plan['characters'],
                   counts={**plan['counts'], 'png':extraction['total_images']}, builds=entries,
                   visual_review='Representative exported head/body parts reviewed; all PNGs structurally audited. Not all frames visually reviewed.',
                   reconstruction='Build canvas/pivot/texture reference only; no original animation rig or gameplay validation')
    (root/'catalog.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    label = {'default':'默认外观','state':'基础状态','ghost':'默认幽灵','overlay':'自然成长覆盖件'}
    lines = ['# 饥荒联机版原版角色贴图参考库', '',
             f"覆盖本机安装源码列出的 **{plan['counts']['characters']} 位可玩角色、{plan['counts']['builds']} 个 build、{extraction['total_images']} 张部件 PNG**。", '',
             '默认外观、年龄/体型/变形/开花状态、默认幽灵和胡须成长覆盖件分别登记。来源为安装版的官方角色列表及默认 skin 映射，未将收藏皮肤、物品或技能特效混入角色清单。', '',
             '![默认头部/部件参考，非完整角色装配](default_heads_overview.png)', '',
             '## 使用方法', '',
             '- 先选角色与状态，打开对应拆件总览，再查看 symbol 文件夹里的原始尺寸 PNG。',
             '- 普通头部不附脖子，保留下颌；头发、五官与衣领归属按实际模板检查。',
             '- SCML 是从 Build 恢复的文件、画布与 pivot 参考；本库不提供完整动作或原始作者骨架。',
             '- 保留透明画布、半透明像素和超界 pivot；不要为视觉居中而紧裁或改原点。',
             '- `catalog.json` 提供角色/build映射与源码证据；每套 `_source_reference.json`、`_reference_audit.json` 保存来源与文件哈希。',
             '- `_sources/` 为配对 build.bin 与图集后生成的完整本地资源包；游戏安装目录与先前用户提供的旺达/Wilson样本均未修改。', '',
             '## 角色与部件', '', '| 角色 | 类型 | Build | PNG | 拆件总览 | SCML |', '| --- | --- | --- | ---: | --- | --- |']
    by_export = {item['name']:item for item in extraction['results']}
    kind_order = {'default': 0, 'state': 1, 'overlay': 2, 'ghost': 3}
    for character in plan['characters']:
        for item in sorted(entries, key=lambda entry: (kind_order[entry['kind']], entry['name'])):
            if item['character_id'] != character['id']:
                continue
            name = item['name']
            lines.append(f"| {character['id']} | {label[item['kind']]} | `{name}` | {by_export[name]['images']} | [查看]({item['contact_sheet']}) | [打开]({item['scml']}) |")
    lines.extend(['', '## 来源与复建', '',
                  '清单依据：`databundles/scripts.zip` 中 `scripts/constants.lua` 的 `DST_CHARACTERLIST`，以及 `scripts/prefabs/skinprefabs.lua` 中各 `*_none` 的 skins 表；具体行号和安装包 SHA-256 见 `roster_plan.json`。', '',
                  '使用工作流 `dst-asset-tools` 的 Build 反编译器；动态图集适配来自 MIT 开源实现，版本和完整许可证保存在 `_tools/decode_dyn_sources.txt`、`_tools/decode_dyn_LICENSE.txt`。', '',
                  '复建工具位于 `_tools/`，路径由参数提供。导出器仅接受显式角色清单，验证输入哈希，不覆盖来源变化或未验证的已有目录。先运行导出，再运行独立 audit，最后生成索引。', '',
                  '在本库根目录运行以下命令；占位路径从工作流私有路径表取得，导出到新的目录以保留当前快照：', '',
                  '```powershell',
                  'python -X utf8 _tools/export_character_library.py --data "<DST_DATA_DIR>" --asset-skill "<工作流根>/skills/dst-asset-tools" --plan roster_plan.json --output "<新库目录>"',
                  'python -X utf8 _tools/audit_reference_library.py --library "<新库目录>"',
                  'python -X utf8 _tools/finalize_reference_library.py --library "<新库目录>"',
                  '```', '',
                  '自动检查覆盖 PNG 解码、SCML 引用/尺寸/路径、透明状态、文件哈希及原点元数据；不等于每帧目视、官方 Spriter 加载或游戏内验证。', ''])
    (root/'INDEX.md').write_text('\n'.join(lines),encoding='utf-8')
    tools = root/'_tools'
    tools.mkdir(exist_ok=True)
    source_root=Path(__file__).resolve().parent
    for name in ('export_character_library.py','audit_reference_library.py','finalize_reference_library.py',
                 'decode_dyn.py','decode_dyn_sources.txt','decode_dyn_LICENSE.txt','decode_dyn_validation.json'):
        if (source_root/name).resolve() != (tools/name).resolve():
            shutil.copy2(source_root/name, tools/name)
    hashes={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [root/'catalog.json',root/'roster_plan.json',root/'extraction_report.json',root/'audit_summary.json',*tools.iterdir()] if p.is_file()}
    (root/'library_manifest.json').write_text(json.dumps(dict(sha256=hashes),indent=2)+'\n',encoding='utf-8')
    print(json.dumps(catalog['counts']))


if __name__=='__main__':
    main()
