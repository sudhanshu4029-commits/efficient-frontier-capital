# Run Excel Solver once on the TANGENCY sheet (maximise Sharpe), then save. Windows host only.
param([Parameter(Mandatory = $true)][string]$Path, [string]$LastCol = "P",
      [int]$SectorFirst = 9, [int]$SectorLast = 9, [double]$MaxStock = 0.10,
      [double]$MaxSector = 0.25)
$full = (Resolve-Path $Path).Path
$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
try {
    $solver = Join-Path $xl.LibraryPath "SOLVER\SOLVER.XLAM"
    $null = $xl.Workbooks.Open($solver)
    $xl.Run("SOLVER.XLAM!Auto_open")
    $wb = $xl.Workbooks.Open($full)
    $ws = $wb.Worksheets.Item("TANGENCY")
    $ws.Activate()
    $chg = "`$B`$2:`$$LastCol`$2"
    $xl.Run("SOLVER.XLAM!SolverReset") | Out-Null
    $xl.Run("SOLVER.XLAM!SolverOk", "`$B`$7", 1, "0", $chg, 1) | Out-Null
    $xl.Run("SOLVER.XLAM!SolverAdd", "`$B`$8", 2, "1") | Out-Null
    $xl.Run("SOLVER.XLAM!SolverAdd", $chg, 3, "0") | Out-Null
    $xl.Run("SOLVER.XLAM!SolverAdd", $chg, 1, "$MaxStock") | Out-Null
    $xl.Run("SOLVER.XLAM!SolverAdd", "`$B`$$SectorFirst`:`$B`$$SectorLast", 1, "$MaxSector") | Out-Null
    $xl.Run("SOLVER.XLAM!SolverOptions", 1000, 1000, 0.0000001) | Out-Null
    $res = $xl.Run("SOLVER.XLAM!SolverSolve", $true)
    $xl.CalculateFull()
    $wb.Save()
    $wb.Close($false)
    Write-Output "solver result code $res"
} finally {
    $xl.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl) | Out-Null
}
