"""Run a local Excalidraw round trip with no cloud calls."""
import json
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
import relay


def check():
    server, url = relay.serve()
    try:
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            relay.OUT = Path(folder)
            browser = pw.chromium.launch(executable_path='/usr/bin/chromium')
            page = browser.new_page(viewport={'width':1360, 'height':840})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url)
            assert relay.ready.wait(12), 'Editor did not connect'
            for command in [
                dict(action='flow',labels=['See','Think','Act']),
                dict(action='connect'),
                dict(action='branch',index=2,labels=['Check'],title='Unclear'),
                dict(action='edit',index=3,labels=['Finish']),
                dict(action='note',title='Hello'),
                dict(action='save'),
            ]:
                relay.apply(relay.normalize(command))
            elements = json.loads(relay.last_file.read_text())['elements']
            assert sum(e['type']=='rectangle' for e in elements)==4
            assert sum(e['type']=='arrow' for e in elements)==3
            labels = {e.get('text') for e in elements}
            assert {'See','Think','Finish','Hello','Unclear','Check'} <= labels
            assert 'Act' not in labels
            assert not errors, errors
            browser.close()
            print('Passed: create, connect, branch, edit, annotate and export.')
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    check()
