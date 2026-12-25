# Run explicitly once. Runtime loads only local files and never contacts the Hub.
[CmdletBinding()]
param(
    [string]$Directory,
    [ValidateSet('Nli', 'Retrieval')][string]$Model = 'Nli'
)

$ErrorActionPreference = 'Stop'
if ($Model -eq 'Retrieval') {
    if (-not $Directory) { $Directory = Join-Path $PSScriptRoot '../cache/claim-e5' }
    $setting = 'CLAIM_RETRIEVAL_MODEL_DIR'
    $revision = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
    $base = "https://huggingface.co/intfloat/multilingual-e5-small/resolve/$revision"
    $files = [ordered]@{
        'tokenizer.json' = '0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39'
        'onnx/model_qint8_avx512_vnni.onnx' = 'dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88'
    }
} else {
    if (-not $Directory) { $Directory = Join-Path $PSScriptRoot '../cache/claim-nli' }
    $setting = 'CLAIM_NLI_MODEL_DIR'
    $revision = 'cdc8277b4682665e2f2e87cd83da7da07b153d75'
    $base = "https://huggingface.co/onnx-community/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7-ONNX/resolve/$revision"
    $files = [ordered]@{
        'config.json' = '14877ff8e4699989ef08bed8fa570a803e1caef0cc0a35cb4372856deabba958'
        'tokenizer.json' = 'ac9bd80d04d21b4df95917bdf7c750cbea28acc30a4462c76ca2b9c86d371863'
        'onnx/model_quantized.onnx' = 'f1920d10296efd121a601b2161e8de9fa0c934a6c0331cd1764fd09a06a83041'
    }
}

$target = New-Item -ItemType Directory -Force -Path $Directory
foreach ($entry in $files.GetEnumerator()) {
    $file = Join-Path $target.FullName (Split-Path -Leaf $entry.Key)
    if (Test-Path -LiteralPath $file) {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $entry.Value) {
            throw "Unexpected file at $file. Choose a clean directory or check it manually."
        }
    } else {
        $temp = "$file.$([guid]::NewGuid()).partial"
        try {
            Invoke-WebRequest -Uri "$base/$($entry.Key)?download=true" -OutFile $temp
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $temp).Hash -ne $entry.Value) {
                throw "Checksum mismatch for $($entry.Key)"
            }
            [System.IO.File]::Move($temp, $file)
        } finally {
            if (Test-Path -LiteralPath $temp) {
                Remove-Item -LiteralPath $temp
            }
        }
    }
    Write-Output "Verified $file"
}
Write-Output "$setting=$($target.FullName)"
