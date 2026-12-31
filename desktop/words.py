"""The words on a picture of a window and where they are, read by Windows itself (its own text reader, nothing to download).

Sky Wave uses it to press what the model names in apps that don't tell Windows what is in them. The picture goes to the
reader through a pipe and is never written to disk: it may show other people's records.
"""
from __future__ import annotations

import base64
import io
import json
import queue
import subprocess
import threading

READER = r"""
$ErrorActionPreference='Stop'; [Console]::OutputEncoding=New-Object Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Foundation,ContentType=WindowsRuntime]
$wait=[WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'}|select -First 1
function Get-Done($job,$type){$t=$wait.MakeGenericMethod($type).Invoke($null,@($job)); $t.Wait(); $t.Result}
$reader=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if(-not $reader){[Console]::Out.WriteLine('none'); exit}
[Console]::Out.WriteLine('ready')
$in=New-Object IO.StreamReader([Console]::OpenStandardInput(),[Text.Encoding]::ASCII,$false,1048576)
while($null -ne ($line=$in.ReadLine())){
 try{
  $bytes=[Convert]::FromBase64String($line); $s=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $w=[IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($s); $w.Write($bytes,0,$bytes.Length); $w.Flush(); $s.Seek(0)
  $d=Get-Done ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $b=Get-Done ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r=Get-Done ($reader.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
  $out=@(foreach($l in $r.Lines){,@(foreach($x in $l.Words){$q=$x.BoundingRect; ,@($x.Text,[int]$q.X,[int]$q.Y,[int]$q.Width,[int]$q.Height)})})
  [Console]::Out.WriteLine((ConvertTo-Json -InputObject $out -Depth 5 -Compress)); $b.Dispose(); $s.Dispose()
 }catch{[Console]::Out.WriteLine('[]')}
}
"""


class Reader:
    def __init__(self):
        self.proc, self.lines, self.failed, self.lock = None, queue.Queue(), 0, threading.Lock()

    def _start(self):
        code = base64.b64encode(READER.encode("utf-16-le")).decode()
        self.lines = queue.Queue()
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._listen, args=(self.proc.stdout, self.lines), daemon=True).start()
        if self.lines.get(timeout=15).strip() != b"ready":
            raise OSError("Windows has no text reader here")

    @staticmethod
    def _listen(out, lines):
        for line in out:
            lines.put(line)
        lines.put(b"")                                          # it ended: nobody waits for more

    def read(self, picture) -> list[list[tuple[str, int, int, int, int]]]:
        """Lines of (word, left, top, width, height) in the picture's own pixels; [] when Windows can't read here."""
        with self.lock:
            if self.failed > 2:
                return []
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                grow = 2 if picture.width <= 2000 else 1.5 if picture.width <= 3000 else 1      # it misses small letters
                big = picture.convert("L").resize((int(picture.width * grow), int(picture.height * grow)))
                big.save(buf := io.BytesIO(), "JPEG", quality=92)
                self.proc.stdin.write(base64.b64encode(buf.getvalue()) + b"\n")
                self.proc.stdin.flush()
                found = json.loads(self.lines.get(timeout=15))
            except (OSError, ValueError, queue.Empty):          # not allowed on this computer, or it hangs: do without
                self.failed += 1
                self.stop()
                return []
            return [[(w[0], *(round(v / grow) for v in w[1:])) for w in line] for line in found]

    def all(self, picture) -> list[list[tuple[str, int, int, int, int]]]:
        """Read whole, then in parts: on a whole window the reader passes over single words that stand by themselves."""
        lines, wide, high = self.read(picture), 450, 280
        for top in range(0, max(1, picture.height - 40), high - 40):
            for left in range(0, max(1, picture.width - 120), wide - 120):
                right, bottom = min(picture.width, left + wide), min(picture.height, top + high)
                for line in self.read(picture.crop((left, top, right, bottom))):
                    known = [w for one in lines for w in one]
                    new = [(t, x + left, y + top, w, h) for t, x, y, w, h in line
                           if (x > 3 or not left) and (y > 3 or not top) and (x + w < right - left - 3 or right == picture.width) and (y + h < bottom - top - 3 or bottom == picture.height)]
                    new = [n for n in new if not any(n[1] < k[1] + k[3] and k[1] < n[1] + n[3] and n[2] < k[2] + k[4] and k[2] < n[2] + n[4] for k in known)]
                    if new:
                        lines.append(new)
        return lines

    def stop(self):
        if self.proc is not None:
            self.proc.kill()
            self.proc = None


READER_ = Reader()
read, stop = READER_.all, READER_.stop
