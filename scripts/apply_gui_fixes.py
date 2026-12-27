import re,glob
from pathlib import Path
def sub(f,old,new):
    p=Path(f);s=p.read_text();assert old in s,(f,old);p.write_text(s.replace(old,new,1))
for f in glob.glob('desktop/qml/*Page.qml'):
    sub(f,'signal command(string name, var payload, var done)','property var command')
p=Path('desktop/qml/Main.qml');s=p.read_text().replace('onCommand: root.command','command: root.command');p.write_text(s)
pal=''.join(f'    palette.{k}: Theme.{v}\n' for k,v in [('window','base'),('windowText','text'),('base','surface0'),('alternateBase','mantle'),('text','text'),('button','surface0'),('buttonText','text'),('highlight','accent'),('highlightedText','accentOn'),('placeholderText','overlay0')])
sub('desktop/qml/Main.qml','    color: Theme.base\n','    color: Theme.base\n'+pal)
sub('desktop/qml/DexPage.qml','page.command("dex.stop-all")','page.command("dex.stop_all")')
sub('daemon/continuityd/core.py','out_dir or (Path(__file__).resolve().parents[2]\n                                                  / "artifacts" / "reports"))','out_dir or state_dir() / "reports")')
c=Path('daemon/continuityd/core.py').read_text()
if not re.search(r'from \.config import [^\n]*state_dir|^\s+state_dir,',c,re.M):
    sub('daemon/continuityd/core.py','from .session import','from .config import state_dir\nfrom .session import')
sub('daemon/continuityd/discovery.py','        return list(found.values())\n','''        # zeroconf also reports our own advertisement; never offer this machine as a peer.
        own_id, own_fp = self.identity.device_id, self.identity.fingerprint
        return [p for p in found.values()
                if p.get("device_id") != own_id and p.get("fingerprint") != own_fp]
''')
sub('daemon/continuityd/session.py','                future.cancel()\n','''                # Not cancel(): CancelledError would slip past the IPC/HTTP error handlers.
                future.set_exception(SessionError("device.offline", "the device disconnected"))
''')
sub('daemon/continuityd/core.py','''        reply = await session.request(Msg.CAMERA_REQUEST,
                                      {"request_id": request_id, "mode": mode}, timeout=15)
''','''        try:
            reply = await session.request(Msg.CAMERA_REQUEST,
                                          {"request_id": request_id, "mode": mode}, timeout=15)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise SessionError("device.offline",
                               "the phone did not answer the camera request") from exc
''')
p=Path('daemon/continuityd/cli.py');s=p.read_text()
s,n=re.subn(r'(except TransportError as exc:\n(?:[^\n]*\n){0,3}?[^\n]*)"code": "internal"',r'\1"code": "daemon.unavailable"',s);assert n;print('cli',n);p.write_text(s)
