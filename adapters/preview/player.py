"""Build a fixed offline player from the Studio stage. No package code is inlined."""
import base64
from functools import lru_cache
from pathlib import Path
import re
import sys

WEB = Path(__file__).resolve().parents[2] / 'web'


@lru_cache(maxsize=None)
def module(path):
    def inject(match):
        child = (path.parent / match[1]).resolve()
        if not child.is_relative_to(WEB) or child.suffix != '.mjs':
            raise ValueError('unexpected module')
        return "from '" + module(child) + "'"
    script = re.sub(r"""from ['"](\.[^'"]+\.mjs)['"]""", inject, path.read_text())
    return "data:text/javascript;base64," + base64.b64encode(script.encode()).decode()


def page():
    html = (WEB / 'stage.html').read_text()
    style = (WEB / 'stage.css').read_text() + Path(__file__).with_name('player.css').read_text()
    policy = "default-src 'none'; img-src data:; connect-src data:; script-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    html = html.replace('<html lang="zh-CN">', '<html lang="zh-CN" data-player>')
    html = html.replace('<link rel="stylesheet" href="/stage.css">', f'<meta http-equiv="Content-Security-Policy" content="{policy}"><style>{style}</style>')
    html = html.replace('src="/stage.mjs"', 'src="' + module(WEB/'stage.mjs') + '"')
    html = html[:html.index('<header>')] + """
<header><span class="brand"><i></i>Avatar Studio</span><h1>桌宠预览</h1>
<span id="identity">本机离线</span><button id="open">打开桌宠包</button>
<input type="file" accept=".avatar" id="file" hidden>
<select id="versions" hidden></select><a hidden id="edit"></a></header>""" + html[html.index('<main>'):]
    html = html.replace('</main>', """</main>
<nav id="tray" aria-label="桌宠操作" hidden>
<div class="quick">
<button id="west" aria-label="向左走">← 走</button>
<button id="east" aria-label="向右走">走 →</button>
<button data-action="wave">招手</button>
<button data-action="pause">暂停</button>
<button id="auto" aria-pressed="true">自主开</button>
<button id="more" aria-expanded="false" aria-controls="extras">更多</button>
</div>
<div id="extras" hidden>
<div><button data-action="left">向左</button><button data-action="front">回正</button>
<button data-action="right">向右</button><button data-action="stop">刹停</button>
<button data-action="reset">回中</button><button data-action="touch">轻触</button></div>
<div><button data-action="open">打开桌宠包</button><button data-action="compare">双屏对照</button>
<button id="closeTray">收起</button><button id="quit">退出</button></div>
</div></nav>""")
    return html.replace('正在校验已保存的模型…', '请选择一个 .avatar 桌宠包').replace('动作舞台 · Avatar Studio','桌宠预览 · Avatar Studio')


if __name__ == '__main__':
    Path(sys.argv[1]).write_text(page())
