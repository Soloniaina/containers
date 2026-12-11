from django.core.exceptions import ValidationError

EXTENSIONS_AUTORISEES = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx"}
MAGIC = {
    b"%PDF": ".pdf", b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"PK\x03\x04": "office", b"\xd0\xcf\x11\xe0": "office",
}
TAILLE_MAX = 10 * 1024 * 1024


def valider_fichier(f):
    import os

    ext = os.path.splitext(f.name)[1].lower()
    if ext not in EXTENSIONS_AUTORISEES:
        raise ValidationError(f"Type de fichier non autorisé ({ext}).")
    if f.size > TAILLE_MAX:
        raise ValidationError("Fichier trop volumineux (10 Mo maximum).")
    head = f.read(8)
    f.seek(0)
    if not any(head.startswith(m) for m in MAGIC):
        raise ValidationError("Le contenu du fichier ne correspond pas à un format autorisé.")
