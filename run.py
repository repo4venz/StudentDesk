"""Starts the study portal and restarts it when the parent applies new settings. Double-click start_portal.bat on Windows."""
import os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))

def main(stdout=None, child=None):
    env = dict(os.environ, STUDENTDESK_SUPERVISED="1", STUDENTDESK_SUPERVISOR_PID=str(os.getpid()))   # V38-B34: serve.py ends when this process ends
    crashes = 0
    while True:
        started = time.time()
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "serve.py")], env=env, cwd=HERE, stdout=stdout, stderr=stdout)
        if child is not None: child["p"] = p
        try:
            code = p.wait()
        except KeyboardInterrupt:
            p.terminate(); print("Portal stopped."); return
        if code == 3:
            print("\nRestarting with the new settings...\n"); time.sleep(1); crashes = 0; continue
        if code == 0: return
        crashes = crashes + 1 if time.time() - started < 30 else 1
        if crashes >= 3:
            print("The portal stopped several times in a row. Read the messages above, then start it again."); return
        print(f"The portal stopped unexpectedly (code {code}). Starting it again in 5 seconds..."); time.sleep(5)

if __name__ == "__main__":
    # start_portal.bat runs "--background" (no window) and then "--banner" (shows the addresses for a while, then closes).
    sys.path.insert(0, HERE)
    if "--banner" in sys.argv:
        from studyportal import launcher
        secs = int(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else 90
        sys.exit(launcher.show_banner(secs))
    if "--background" in sys.argv:
        from studyportal import launcher
        sys.exit(launcher.background(main))
    main()
