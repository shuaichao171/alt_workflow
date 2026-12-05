"""Origin 宿主端的本次运行证据；只发布独立暂存目录内已核验的产物。"""
import csv
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import traceback
import uuid


def safe_name(value):
    if not isinstance(value, str) or not value or value in ('.', '..') or any(c in value for c in '/\\\x00\r\n:*?"<>|'):
        raise ValueError('无效输出文件名：%r' % value)
    return value


def require_com(value, operation):
    if not value:
        raise RuntimeError('Origin COM %s 返回失败：%r' % (operation, value))


def execute_command(path):
    value = str(path).replace('\\', '/')
    if any(c in value for c in ('"', '\r', '\n')):
        raise ValueError('run -pyf 路径含无法安全传递的字符')
    return 'run -pyf "%s";' % value


def json_write(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
    os.replace(temp, path)


class RunArtifacts:
    def __init__(self, out):
        self.out = Path(out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4().hex
        self.root = self.out / '_origin_tmp' / self.run_id
        self.root.mkdir(parents=True, exist_ok=False)
        self.artifacts = self.root / 'artifacts'
        self.artifacts.mkdir()
        self.status_path = self.root / 'inner_status.json'
        self.errors = []

    def render(self, template, **values):
        text = Path(template).read_text(encoding='utf-8')
        values.update(RUN_ID=self.run_id, STATUS=str(self.status_path))
        text = re.sub(r'@@([A-Z_]+)@@', lambda match: repr(values[match.group(1)]), text)
        path = self.root / Path(template).name
        compile(text, str(path), 'exec')  # COM 启动前发现模板/路径语法错误
        path.write_text(text, encoding='utf-8')
        return path

    def record_exception(self, label):
        self.errors.append(label + '\n' + traceback.format_exc())

    def check_status(self):
        if not self.status_path.is_file():
            raise RuntimeError('缺少本次 inner 完成记录')
        status = json.loads(self.status_path.read_text(encoding='utf-8'))
        if status.get('run_id') != self.run_id or status.get('status') != 'completed':
            raise RuntimeError('inner 未成功完成本次运行：%s' % status)
        files = status.get('artifacts')
        if not isinstance(files, list) or not files or len(set(files)) != len(files):
            raise RuntimeError('inner 产物清单为空、重复或无效')
        return files

    def validate(self, names):
        for name in names:
            path = self.artifacts / name
            if path.is_symlink() or not path.resolve().is_relative_to(self.artifacts.resolve()):
                raise RuntimeError('产物路径越界：%s' % name)
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError('本次产物缺失或为空：%s' % name)
            if path.suffix.lower() == '.png':
                from PIL import Image
                with Image.open(path) as image:
                    if image.format != 'PNG':
                        raise RuntimeError('产物不是 PNG：%s' % name)
                    image.verify()
                with Image.open(path) as image:
                    image.load()
            elif path.suffix.lower() == '.csv':
                with path.open(encoding='utf-8-sig', newline='') as stream:
                    if sum(1 for _ in csv.reader(stream)) < 3:
                        raise RuntimeError('CSV 缺少三行列标签：%s' % name)
            elif path.suffix.lower() == '.json':
                json.loads(path.read_text(encoding='utf-8'))

    def publish(self, names, manifest_name):
        self.validate(names)
        records = []
        transfers = []
        for name in names:
            source = self.artifacts / name
            target = self.out / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink() or not target.resolve().is_relative_to(self.out):
                raise RuntimeError('交付路径越界：%s' % name)
            records.append({'file': name, 'sha256': hashlib.sha256(source.read_bytes()).hexdigest()})
            transfers.append((source, target))
        # 多文件替换并非事务；先使固定完成标记失效，避免失败后旧清单描述混合产物。
        json_write(self.out / manifest_name, {'run_id': self.run_id, 'status': 'publishing', 'artifacts': records})
        for source, target in transfers:
            os.replace(source, target)
        json_write(self.out / manifest_name, {'run_id': self.run_id, 'status': 'completed', 'artifacts': records})

    def finish(self, succeeded):
        if not succeeded:
            json_write(self.root / 'host_status.json', {'run_id': self.run_id, 'status': 'failed', 'errors': self.errors})
            print('失败；本次诊断保留在:', self.root)
            for error in self.errors:
                print(error)
            return 1
        shutil.rmtree(self.root)
        return 0
