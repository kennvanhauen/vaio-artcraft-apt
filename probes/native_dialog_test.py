#!/usr/bin/env python3
"""Exercise native GTK Open/Save dialogs using synthetic files and owned windows."""
import ctypes,json,os,re,subprocess,time,sys
from pathlib import Path
from vaio_test_support import App
base=Path('/tmp/vaio-everyday')
app=App(base/'dialogs',7986,binary=os.environ.get('VAIO_TEST_BINARY','/usr/bin/wordcraft-vaio'),file=base/'report.docx')
result={};pickers=[]
x11=ctypes.CDLL('libX11.so.6');xtst=ctypes.CDLL('libXtst.so.6')
x11.XOpenDisplay.argtypes=[ctypes.c_char_p];x11.XOpenDisplay.restype=ctypes.c_void_p
x11.XStringToKeysym.argtypes=[ctypes.c_char_p];x11.XStringToKeysym.restype=ctypes.c_ulong
x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong];x11.XKeysymToKeycode.restype=ctypes.c_ubyte
x11.XSetInputFocus.argtypes=[ctypes.c_void_p,ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
x11.XRaiseWindow.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
x11.XFlush.argtypes=[ctypes.c_void_p];x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
display=x11.XOpenDisplay(b':0')
if not display:raise RuntimeError('No X display')
def key(name,pressed):
    code=x11.XKeysymToKeycode(display,x11.XStringToKeysym(name.encode()))
    if not code:raise RuntimeError('No test key: '+name)
    xtst.XTestFakeKeyEvent(display,code,int(pressed),0)
def tap(name):key(name,True);key(name,False)
def chord(mod,name):key(mod,True);tap(name);key(mod,False);x11.XFlush(display);time.sleep(.15)
def type_path(path):
    names={'/':'slash','-':'minus','.':'period',' ':'space'}
    for c in str(path):tap(names.get(c,c))
    x11.XFlush(display);time.sleep(.2)
def picker():
    until=time.monotonic()+25
    while time.monotonic()<until:
        rows=subprocess.check_output(['ps','-eo','pid,ppid,comm']).decode().splitlines()
        pids=[int(p[0]) for line in rows for p in [line.split()] if len(p)==3 and p[1]==str(app.process.pid) and p[2]=='zenity']
        if pids:
            pid=pids[0]
            pickers.append(pid)
            # Find only this app's chooser. Running xprop on every desktop
            # window can outlast the authenticated channel on the Atom.
            found=subprocess.run(['xdotool','search','--onlyvisible','--pid',str(pid)],
                                 stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            for wid in found.stdout.decode().splitlines():
                details=subprocess.check_output(['xdotool','getwindowgeometry','--shell',wid]).decode()
                fields=dict(row.split('=',1) for row in details.splitlines() if '=' in row)
                if int(fields.get('WIDTH',0))<150 or int(fields.get('HEIGHT',0))<100:continue
                window=int(wid);x11.XRaiseWindow(display,window);x11.XSetInputFocus(display,window,2,0);x11.XFlush(display)
                time.sleep(.7);return pid,window
        time.sleep(.25)
    raise RuntimeError('Native file chooser not observed')
try:
    app.request('ui.resize',{'width':1100,'height':650})
    time.sleep(1)
    app.execute('file.open')
    pid,window=picker()
    result['open_dialog_observed']=True
    # The app must continue servicing requests while a native chooser is open.
    result['responsive_during_open']=bool(app.request('ui.inspect'))
    chord('Control_L','l');type_path(base/'edited.docx');tap('Return');x11.XFlush(display)
    until=time.monotonic()+25
    while time.monotonic()<until:
        state=app.request('ui.inspect')
        if state['title']=='edited':break
        time.sleep(.3)
    assert state['title']=='edited',state['title']
    result['open_selected_file']=True
    app.execute('file.saveAs')
    pid,window=picker();result['save_dialog_observed']=True
    target=base/('native-bare.docx' if '--bare' in sys.argv else 'native-saved.docx')
    typed=target.with_suffix('') if '--bare' in sys.argv else target
    if target.exists():target.unlink() # disposable test output only
    chord('Alt_L','n');chord('Control_L','a');type_path(typed);tap('Return');x11.XFlush(display)
    until=time.monotonic()+25
    while time.monotonic()<until and not target.exists():time.sleep(.25)
    assert target.exists(),'Native save did not produce output'
    content=subprocess.check_output([os.environ.get('VAIO_WORDCRAFT_CLI','/usr/bin/wordcraft-vaio-cli'),'text',str(target)]).decode()
    assert os.environ.get('VAIO_TEST_EXPECTED_TEXT','Final edited sentence.') in content
    result['save_selected_file']=True
    if '--bare' in sys.argv:
        marker=b'Existing synthetic file: must remain unchanged when replacement is cancelled.'
        protected=base/'protected.docx'
        protected.write_bytes(marker)
        until=time.monotonic()+20
        while time.monotonic()<until:
            if app.request('ui.inspect')['title']==target.stem:break
            time.sleep(.3)
        else:raise AssertionError('First Save As has not completed')
        app.execute('file.saveAs');pid,window=picker()
        chord('Alt_L','n');chord('Control_L','a');type_path(protected.with_suffix(''));tap('Return');x11.XFlush(display)
        # The picker is native. The normalized-name prompt belongs to the
        # document window in 0.21, so cancel that exact hosted dialog.
        until=time.monotonic()+15
        while time.monotonic()<until:
            dialogs=app.request('ui.inspect')['dialogs']
            if dialogs:break
            time.sleep(.3)
        assert len(dialogs)==1,'Expected a hosted overwrite prompt'
        window=subprocess.check_output(['xdotool','getactivewindow']).decode().strip()
        assert int(subprocess.check_output(['xdotool','getwindowpid',window]))==app.process.pid
        subprocess.check_call(['import','-window',window,str(base/'word-replace.png')],timeout=12)
        result['normalized_overwrite_confirmation_observed']=True
        app.request('ui.dialog.cancel',{'dialog':dialogs[0]['id']})
        time.sleep(1)
        assert not app.request('ui.inspect')['dialogs'],'Overwrite prompt still open'
        assert protected.read_bytes()==marker,'Normalized save overwrote without agreement'
        result['cancelled_overwrite_preserves_existing_file']=True
    result['passed']=True
except Exception as error:result.update(passed=False,error=str(error))
finally:
    for pid in pickers:
        try:
            status=Path('/proc/%d/status'%pid).read_text()
            if re.search(r'^PPid:\s+%d$'%app.process.pid,status,re.M):os.kill(pid,15)
        except OSError:pass
    x11.XCloseDisplay(display);app.close()
result['timings']=app.timings
(base/('native-bare-result.json' if '--bare' in sys.argv else 'native-dialog-result.json')).write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
raise SystemExit(0 if result.get('passed') else 1)
