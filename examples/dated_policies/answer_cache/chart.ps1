# Rebuild the chart on Windows with .NET System.Drawing and Segoe UI.
# Alejandro Montejo de Luna
param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $OutputPath) { throw 'Choose a new PNG path' }
Add-Type -AssemblyName System.Drawing
$data = (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot 'results.json') | ConvertFrom-Json).'600'
$bitmap = [Drawing.Bitmap]::new(1440,1260)
$canvas = [Drawing.Graphics]::FromImage($bitmap)
$canvas.TextRenderingHint = 'AntiAliasGridFit'
$canvas.SmoothingMode = 'AntiAlias'
$paper = '#F8F7F1'
$ink = '#102D40'
$dim = '#425F70'
$teal = '#006F72'
$red = '#B63D1B'
function Draw-Panel($x,$y,$w,$h,$hex) {
    $brush = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($hex))
    $canvas.FillRectangle($brush,[int]$x,[int]$y,[int]$w,[int]$h)
    $brush.Dispose()
}
function Draw-Label($str,$x,$y,$size,$hex,$bold=$false) {
    $style = if ($bold) { [Drawing.FontStyle]::Bold } else { [Drawing.FontStyle]::Regular }
    $font = [Drawing.Font]::new('Segoe UI',$size,$style,[Drawing.GraphicsUnit]::Pixel)
    $brush = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($hex))
    $canvas.DrawString([string]$str,$font,$brush,[float]$x,[float]$y)
    $font.Dispose()
    $brush.Dispose()
}
Draw-Panel 0 0 1440 1260 $paper
Draw-Panel 72 66 40 12 $teal
Draw-Label 'IA EN PRODUCCIÓN    /    RAG Y PERMISOS' 126 48 28 $teal $true
Draw-Label '¿Sigue siendo válida la respuesta?' 64 110 75 $ink $true
Draw-Label "$($data.ttl.requests) consultas sintéticas  ·  40 casos repetidos en 9 rondas  ·  Caducidad de 10 min" 70 220 33 $dim
Draw-Panel 76 300 1288 2 '#BBCCCE'
Draw-Label 'REUTILIZACIÓN DE RESPUESTAS' 71 334 26 $dim $true
Draw-Panel 890 343 25 25 $teal
Draw-Label 'Correctas' 926 334 28 $teal $true
Draw-Panel 1149 343 25 25 $red
Draw-Label 'Erróneas' 1185 334 28 $red $true
$names = @('Solo caducidad','Revisar solo la cita','Vaciar tras cada cambio','Revisar todas las fuentes aplicables')
$keys = @('ttl','citation','flush','evidence')
for ($i=0;$i -lt 4;$i++) {
    $r = $data.($keys[$i])
    if ($r.correct_hits + $r.errors -ne $r.hits) {throw 'Expected all errors to be cache hits'}
    $y = 407 + $i * 132
    $w = [int]($r.correct_hits*3.25)
    $err = [int]($r.errors*3.25)
    Draw-Label $names[$i] 71 $y 34 $ink $true
    Draw-Panel 77 ($y+61) $w 28 $teal
    if ($err -gt 0) { Draw-Panel (77+$w) ($y+61) $err 28 $red }
    Draw-Label $r.correct_hits 926 ($y+17) 53 $teal $true
    Draw-Label $r.errors 1185 ($y+17) 53 $red $true
}
Draw-Panel 76 948 1288 150 '#E0EFEB'
Draw-Label "Con cero errores observados, revisar las fuentes permitió" 99 965 35 $ink $true
Draw-Label "reutilizar $($data.evidence.correct_hits) respuestas frente a $($data.flush.correct_hits) al vaciar la caché." 99 1019 35 $ink $true
Draw-Label 'Las barras cuentan respuestas reutilizadas. Cada consulta se contrastó con una lectura sin caché.' 71 1130 26 $dim
Draw-Label 'Alejandro Montejo de Luna' 71 1185 27 $ink $true
Draw-Label 'Python   /   SQLite   /   Datos sintéticos' 880 1185 26 $dim
$bitmap.Save($OutputPath,[Drawing.Imaging.ImageFormat]::Png)
$canvas.Dispose()
$bitmap.Dispose()
