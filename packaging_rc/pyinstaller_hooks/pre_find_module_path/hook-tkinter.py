# Some build environments prevent the default PyInstaller pre-find hook
# from initializing Tcl despite an installed Tk runtime. The Windows spec
# collects the Tcl/Tk libraries explicitly from the selected Python installation.


def pre_find_module_path(hook_api):
    return
