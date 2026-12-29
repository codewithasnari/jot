"""Jot.exe is Python plus this file. It runs the jot.pyw next to it, so an update only has to replace that one."""
import os
import runpy
import sys

script = os.path.join(os.path.dirname(os.path.realpath(sys.executable)), "jot.pyw")
args = sys.argv[1:]
known = [os.path.normcase(script), os.path.normcase(script + ".new")]  # .new: an update being tried out
if args and os.path.normcase(os.path.realpath(args[0])) in known:
    script = args.pop(0)  # called the way Python is: Jot.exe jot.pyw ...
sys.argv = [script] + args
runpy.run_path(script, run_name="__main__")
