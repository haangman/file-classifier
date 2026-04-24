"""pytest 루트 conftest — 프로젝트 루트를 sys.path에 추가하여 모듈 임포트 허용."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
