# MT5 price history archive

The data is in the release assets of tag `history-2026-12-24`, not in git.

- `mt5-history-part-NNN.tar.zst`: MetaTrader 5 price files (`.hcc` one-minute history, `.hc` timeframe caches, `.tkc` ticks and their `ticks.dat` index). Paths are relative to the history root; the broker server folders are renamed `server-1`, `server-2`, ...
- `research-pulls.tar.zst`: price files that research scripts pulled from MT5.
- `manifest.tsv.zst`: one line per file (SHA-256, size, asset, path).

Account caches, mail, trade records and settings are not included.

## Restore (PowerShell)

```powershell
gh release download history-2026-12-24 -R Blackl1stV35/mt5-history-archive -D D:\mt5-restore
```

With MetaTrader closed:

```powershell
Get-ChildItem D:\mt5-restore\mt5-history-part-*.tar.zst | ForEach-Object { tar -xf $_.FullName -C D:\MT5_history }
```

After extracting, rename each `bases\server-N` folder to your own server folder name (MetaTrader: File, Open Data Folder, `bases`). The list of original names is in `alias.json`, kept only on the PC that made the archive.

`upload.py` made the archive and can be run again to resume or to check it.
