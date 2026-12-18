import os

# Check if the current OS is Windows
try:
    from win11toast import notify as _notify
    from win11toast import toast as _toast
except ImportError:
    _notify = None
    _toast = None
app_id = 'BlueArchiveAutoScript.exe'
icon_path = '/gui/assets/logo.png'


def get_root_path():
    start_path = os.path.abspath(os.path.dirname(__file__))
    root_path = start_path
    while True:
        try:
            if os.path.isfile(os.path.join(root_path, "window.py")):
                return root_path
        except OSError:
            pass
        parent = os.path.dirname(root_path)
        if parent == root_path:
            return os.path.dirname(start_path)
        root_path = parent


def notify(title=None, body=None):
    if _notify is None:
        print(f"{title}: {body}")
        return

    root_path = get_root_path()
    _notify(
        title=title,
        body=body,
        app_id='BlueArchiveAutoScript.exe',
        icon=root_path + icon_path,
    )


def toast(title=None, body=None, button=None, duration=None):
    if _toast is None:
        print(f"{title}: {body}")
        return None

    root_path = get_root_path()
    return _toast(
        title=title,
        body=body,
        app_id='BlueArchiveAutoScript.exe',
        icon=root_path + icon_path,
        button=button,
        duration=duration
    )
