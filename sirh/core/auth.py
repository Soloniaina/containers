from django.contrib.auth.backends import RemoteUserBackend


class ADRemoteUserBackend(RemoteUserBackend):
    """Nettoie l'identité Kerberos (DOMAINE\\user ou user@REALM) en sAMAccountName.
    Le compte est créé à la première connexion mais n'a AUCUN droit tant qu'un
    administrateur ne lui a pas attribué un profil."""

    create_unknown_user = True

    def clean_username(self, username):
        username = username.split("\\")[-1]
        return username.split("@")[0].lower()
