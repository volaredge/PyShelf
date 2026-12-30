"""Write a PyInstaller version resource from the application's release metadata."""

from pyshelf import APP_NAME, COPYRIGHT, DESCRIPTION, PROJECT_URL, RELEASE, __author__, __version__


def write_resource(path):
    if (
        len(RELEASE) != 3
        or not 1000 <= RELEASE[0] <= 9999
        or not all(isinstance(n, int) and 0 <= n <= 65535 for n in RELEASE)
    ):
        raise ValueError("版本号需为四位年份、大版本、小版本，各段须为 0 到 65535 的整数")
    numeric = (*RELEASE, 0)
    fields = {
        "CompanyName": __author__,
        "FileDescription": f"{APP_NAME} · {DESCRIPTION}",
        "FileVersion": __version__,
        "InternalName": APP_NAME,
        "LegalCopyright": COPYRIGHT,
        "OriginalFilename": APP_NAME + ".exe",
        "ProductName": APP_NAME,
        "ProductVersion": __version__,
        "Author": __author__,
        "Comments": f"作者 {__author__} · {PROJECT_URL}",
    }
    strings = ",\n".join(f"StringStruct({k!r}, {v!r})" for k, v in fields.items())
    path.write_text(
        f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={numeric}, prodvers={numeric}),
    kids=[
        StringFileInfo([StringTable('080404B0', [{strings}])]),
        VarFileInfo([VarStruct('Translation', [0x0804, 1200])])
    ]
)
""",
        encoding="utf-8",
    )
