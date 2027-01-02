# What is not in the repository

| Not included | How to get it |
|---|---|
| COA workbooks and PDFs | `run.py add-data` lists the official links and puts your downloads in place |
| Qwen3-0.6B weights (1.5 GB) | `run.py fetch-model` |
| Sampaguita's training (39 MB) | `run.py fetch-model`, from the release. Release v0.1.0 does not include the calibration files |
| Qwen3.5-4B (4.2 GB) and the llama.cpp server for Windows (0.7 GB) | `run.py fetch-local-model` |
| Evidence ZIPs and the largest ledgers | Not published |

Tests that need one of these are skipped, and the reason names the file.
