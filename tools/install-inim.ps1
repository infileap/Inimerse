# Install the "inim" command, file associations and verse:// handler on Windows.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
& python "$here\inim.py" install-shell --platform windows @args
exit $LASTEXITCODE
