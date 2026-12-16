# -*- coding: utf-8 -*-
"""从 .pptx/.docx 中抽出内嵌的 Origin 图对象（progId 为 Origin*.Graph），保存为可被 Origin 打开的 .opj。

用法（不要加 -I）:
    python skills/origin-plot/scripts/ole_extract.py <文件.pptx|.docx> <输出目录>

随后对每个 .opj 运行：opju_export.py <xxx.opj> <目录> --datasets
内嵌对象是 OLE 复合文档，其中的 Contents 流就是 Origin 项目（文件头 CPYA/CPYUA）。
全程在内存中读取复合文档。同名 .opj 已存在时，另存为 _2.opj、_3.opj 等。
"""
import os, posixpath, re, sys, zipfile
from itertools import count
from _run_artifacts import safe_name


def read_contents(blob):
    import pythoncom
    import winerror
    # 在内存中构造复合文档，释放 ILockBytes 时自动释放底层缓冲区。
    memory = pythoncom.CreateILockBytesOnHGlobal(0, True)
    if memory.WriteAt(0, blob) != len(blob):
        raise OSError('内嵌 Origin 对象写入内存不完整')
    st = pythoncom.StgOpenStorageOnILockBytes(memory, None, 0x10, None, 0)  # STGM_SHARE_EXCLUSIVE | READ
    try:
        s = st.OpenStream('Contents', None, 0x10, 0)
    except pythoncom.com_error as exc:
        if exc.hresult == winerror.STG_E_FILENOTFOUND:
            return None
        raise
    data = bytearray()
    while chunk := s.Read(1 << 20):
        data.extend(chunk)
    return data


def save_project(out, stem, data):
    # 同一文档也可能有多个不同目录下的同名对象。独占创建，避免并发覆盖。
    safe_name(stem)
    for n in count(1):
        name = stem + ('' if n == 1 else '_%d' % n) + '.opj'
        try:
            stream = open(os.path.join(out, name), 'xb')
        except FileExistsError:
            continue
        with stream:
            stream.write(data)
        return name


def extract(z, out):
    parts = [n for n in z.namelist() if n.endswith('.xml') and ('/slides/slide' in n or n == 'word/document.xml')]
    seen = set()
    for part in sorted(parts, key=lambda n: [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', n)]):
        x = z.read(part).decode('utf-8', 'ignore')
        if 'Origin' not in x:
            continue
        d, b = posixpath.split(part)
        rx = z.read(posixpath.join(d, '_rels', b + '.rels')).decode('utf-8')
        rels = {}
        for r in re.findall(r'<Relationship [^>]*/>', rx):
            rels[re.search(r'Id="([^"]+)"', r).group(1)] = re.search(r'Target="([^"]+)"', r).group(1)
        text = ' / '.join(t for t in re.findall(r'<a:t>([^<]*)</a:t>', x) if t.strip())[:100]
        for m in re.finditer(r'<(?:p:oleObj|o:OLEObject)\b[^>]*>', x):
            tag = m.group(0)
            pid = re.search(r'(?:progId|ProgID)="([^"]+)"', tag)
            rid = re.search(r'r:id="([^"]+)"', tag)
            if not pid or not pid.group(1).startswith('Origin') or not rid:
                continue
            tgt = posixpath.normpath(posixpath.join(d, rels[rid.group(1)]))
            if tgt in seen:
                continue
            seen.add(tgt)
            stem = '%s_%s' % (os.path.splitext(b)[0], os.path.splitext(posixpath.basename(tgt))[0])
            data = read_contents(z.read(tgt))
            if not data:
                print('跳过（无 Contents 流）:', stem)
                continue
            name = save_project(out, stem, data)
            print('%s  %s  %d 字节 | %s' % (name, pid.group(1), len(data), text))


def main():
    src, out = sys.argv[1], os.path.abspath(sys.argv[2])
    os.makedirs(out, exist_ok=True)
    with zipfile.ZipFile(src) as z:
        extract(z, out)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
