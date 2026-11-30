import subprocess
import sys
import threading


def forward(source, destination):
    connected = True
    while chunk := source.read1(65536):
        if connected:
            try:
                destination.write(chunk)
                destination.flush()
            except OSError:
                # Continue draining when the MCP client has disconnected.
                connected = False


try:
    # Allocate a hidden console without setting SW_HIDE on future GUI windows.
    # The worker is detached by Node for background commands and stays alive
    # until PowerShell finishes, independently of the MCP connection.
    child = subprocess.Popen(
        sys.argv[1:],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
except OSError as error:
    print(str(error), file=sys.stderr)
    sys.exit(1)

streams = [
    threading.Thread(target=forward, args=(child.stdout, sys.stdout.buffer)),
    threading.Thread(target=forward, args=(child.stderr, sys.stderr.buffer)),
]
for thread in streams:
    thread.start()
exit_code = child.wait()
for thread in streams:
    thread.join()
sys.exit(exit_code)
