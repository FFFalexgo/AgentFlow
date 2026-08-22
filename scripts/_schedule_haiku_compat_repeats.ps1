$currentRun = 'results\dispute-policy-suite-agentflow-haiku45-compat-35-run1-20260821'
$caseNames = Get-ChildItem fixtures\dispute_policy_cases -Filter 'p*.json' |
    Where-Object {
        $_.BaseName -match '^p(0[1-9]|[12][0-9]|30)_' -or
        $_.BaseName -in @(
            'p31_corporate_fraud_no_form_path',
            'p35_tsys_50_regular_boundary',
            'p42_nccs_recurring_under_50_regular_exception',
            'p46_nonfraud_canadian_mail_path',
            'p47_us_nonfraud_direct_form_path'
        )
    } |
    Sort-Object Name |
    Select-Object -ExpandProperty BaseName

while (@(Get-ChildItem $currentRun -Directory -ErrorAction SilentlyContinue |
    Where-Object { Test-Path (Join-Path $_.FullName 'graph-report.json') }).Count -lt 35) {
    Start-Sleep -Seconds 20
}

foreach ($run in @(
    @{ Arm = 'graph'; Name = 'dispute-policy-suite-agentflow-haiku45-compat-35-run2-20260821' },
    @{ Arm = 'graph'; Name = 'dispute-policy-suite-agentflow-haiku45-compat-35-run3-20260821' },
    @{ Arm = 'baseline'; Name = 'dispute-policy-suite-baseline-haiku45-compat-35-run2-20260821' },
    @{ Arm = 'baseline'; Name = 'dispute-policy-suite-baseline-haiku45-compat-35-run3-20260821' }
)) {
    $caseArgs = foreach ($caseName in $caseNames) { '--case'; $caseName }
    $arguments = @(
        'scripts\run_dispute_policy_suite.py', @caseArgs,
        '--arm', $run.Arm,
        '--model', 'anthropic/claude-haiku-4.5',
        '--agent-provider', 'openrouter-haiku',
        '--customer-model', 'gpt-5.6-terra',
        '--reasoning-effort', 'medium',
        '--customer-reasoning-effort', 'medium',
        '--workers', '2',
        '--output-dir', (Join-Path 'results' $run.Name)
    )
    & .\.venv\Scripts\python.exe @arguments *> (Join-Path 'results' "$($run.Name).runner.log")
}
