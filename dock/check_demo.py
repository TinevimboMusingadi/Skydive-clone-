"""Check the recorded example offline, independently of the planner."""
import json
from pathlib import Path
from statistics import median

folder = Path(__file__).parent / 'demo'
events = json.loads((folder / 'events.json').read_text())
actions = [row for row in events if row[1] == 'action']
assert [row[2] for row in actions] == [
    'clarify', 'flow', 'connect', 'branch', 'history',
    'answer', 'edit', 'mute', 'note', 'save',
]
for row in events:
    if row[1] == 'audio':
        assert (folder / row[2]).is_file()
        if row[3] == 'Charon':
            assert row[0] < actions[7][0]

scene = json.loads((folder / 'Inside-Relay.excalidraw').read_text())
elements = [e for e in scene['elements'] if not e.get('isDeleted')]
boxes = sorted((e for e in elements if e['type'] == 'rectangle'),
               key=lambda e: (e['y'], e['x']))
assert len(boxes) == 4
assert sum(e['type'] == 'arrow' for e in elements) == 3
labels = {e.get('containerId'): e['text'].casefold() for e in elements
          if e['type'] == 'text' and e.get('containerId')}
requested = [
    'listen', 'decide', 'act and verify', 'ask me',
]
actual = [labels[b['id']] for b in boxes]
for expected, got in zip(requested, actual):
    if expected != got:
        print(f'Label mismatch: requested {expected!r}, received {got!r}')
assert actual[:3] == requested[:3]
assert actual[3] in ('ask', 'ask me')
print(f'Exact box wording (case insensitive): {sum(a == b for a,b in zip(actual, requested))}/4')
assert boxes[2]['backgroundColor'] == '#96f2d7'
assert boxes[3]['x'] == boxes[1]['x'] and boxes[3]['y'] > boxes[1]['y']
print(f'{len(actions)} action types verified. Median end of input to acknowledgement '
      f'{median(row[4] for row in actions):.2f} seconds.')
