# File Size Formatter

A tiny, dependency-free Python smoke test utility that formats file sizes into human-readable units (B, KB, MB, GB, TB, PB).

## Function

`format_file_size(size_in_bytes: float) -> str`

- `size_in_bytes`: Non-negative size in bytes.
- Returns: Human-readable string such as `1.23 KB` or `45 B`.

## Usage

```python
from src.file_size import format_file_size

print(format_file_size(1024))        # 1.00 KB
print(format_file_size(123456789))   # 117.74 MB
```

## Project Structure

- `src/file_size.py` - implementation
- `metadata.json` - project metadata