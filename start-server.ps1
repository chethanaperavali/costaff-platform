Set-Location "c:\Users\Chethana P\CoStaff\expense-management\frontend"
Start-Process -FilePath "node.exe" -ArgumentList "node_modules\next\dist\bin\next","start" -WorkingDirectory "c:\Users\Chethana P\CoStaff\expense-management\frontend" -WindowStyle Hidden
Start-Sleep -Seconds 5
netstat -ano | Select-String ":3000"
