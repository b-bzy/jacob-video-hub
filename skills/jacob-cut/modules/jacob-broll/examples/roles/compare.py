import json
import sys
from pathlib import Path

actual = Path(sys.argv[1])
expected = json.loads((Path(__file__).parent / "expected/events.json").read_text())
events = json.loads((actual / "events.json").read_text())
events["beats"] = json.loads((actual / "input.json").read_text())["beats"]
for key, value in expected.items():
    if events[key] != value:
        raise SystemExit(f"{key} 与预期不符")
print("事件与预期一致，创意待审")
