def format_file_size(size_in_bytes: float) -> str:
    """Format a file size in bytes into a human-readable string.

    Args:
        size_in_bytes: Size in bytes (non-negative).

    Returns:
        A string like "1.23 KB" or "45 B".
    """
    if size_in_bytes < 0:
        raise ValueError("size_in_bytes must be non-negative")

    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(size_in_bytes)
    unit_index = 0

    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024
        unit_index += 1

    if unit_index == 0:
        return f"{int(size)} {units[unit_index]}"
    return f"{size:.2f} {units[unit_index]}"


if __name__ == "__main__":
    print(format_file_size(1024))
    print(format_file_size(123456789))