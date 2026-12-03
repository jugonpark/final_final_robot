param([string]$OutputDir = '.tmp/voice-phase2/tts')
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $OutputDir | Out-Null
$outPath = (Resolve-Path $OutputDir).Path
$speaker = New-Object -ComObject SAPI.SpVoice
$tokens = $speaker.GetVoices()
$voices = @()
$chosen = $null
for ($index = 0; $index -lt $tokens.Count; $index++) {
    $token = $tokens.Item($index)
    $language = $token.GetAttribute('Language')
    $voices += @{ name = $token.GetDescription(); language_hex = $language }
    if ($language -match '(^|;)0?412(;|$)') { $chosen = $token }
}
$result = @{ source = 'Windows SAPI installed voices; generated speech, NOT human recording'; voices = $voices; korean_available = ($null -ne $chosen); files = @() }
if ($null -ne $chosen) {
    $speaker.Voice = $chosen
    $result.selected_voice = $chosen.GetDescription()
    $phrases = @(
        '앞으로 10센티미터 이동해.', '뒤로 15센티미터 이동해.',
        '왼쪽으로 20센티미터 가.', '오른쪽으로 5센티미터 가.',
        '앞으로 10센티미터 가고 뒤로 5센티미터 가.',
        '첫 번째 동작을 15센티미터로 수정해.', '레이더 상태 알려줘.',
        '지금 왜 멈춰 있어?', '카메라 화면 보여줘.', '수동 제어 모드로 바꿔줘.',
        '멈춰.', '긴급 정지.', '정지하지 마.', '멈춰라는 명령을 설명해 줘.'
    )
    for ($index = 0; $index -lt $phrases.Count; $index++) {
        $file = Join-Path $outPath ('ko-{0:D2}.wav' -f ($index + 1))
        $stream = New-Object -ComObject SAPI.SpFileStream
        try {
            $stream.Open($file, 3, $false)
            $speaker.AudioOutputStream = $stream
            [void]$speaker.Speak($phrases[$index])
        } finally { $stream.Close() }
        $result.files += @{ file = [IO.Path]::GetFileName($file); reference = $phrases[$index]; kind = 'synthetic_tts' }
    }
}
$result | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 (Join-Path $outPath 'manifest.json')
$result | ConvertTo-Json -Depth 6
