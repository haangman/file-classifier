"""pytest 루트 conftest — 프로젝트 루트를 sys.path에 추가하여 모듈 임포트 허용.

`sample-project/`는 분류기 동작 검증을 위한 가상 프로젝트라 그 안의 *.py 파일들은
실제로 실행되거나 수집되어선 안 된다. 명시적으로 컬렉션에서 제외한다.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 가상 프로젝트는 분류 대상이지 테스트 대상이 아님
collect_ignore_glob = ["sample-project/*", "sample-output/*"]
