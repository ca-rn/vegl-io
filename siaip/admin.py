"""
Gestione utenti da riga di comando (serve soprattutto per creare il primo amministratore).

  python -m siaip.admin -c /config/config.toml add admin --group admin
  python -m siaip.admin -c /config/config.toml passwd admin
  python -m siaip.admin -c /config/config.toml list
  python -m siaip.admin -c /config/config.toml reset-2fa mario     (telefono perso)

Con Docker:  sudo docker exec -it siaip python -m siaip.admin add admin --group admin
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys

from . import auth
from .server import Config
from .store import Store


def ask_password() -> str:
    while True:
        pw = getpass.getpass("Nuova password: ")
        err = auth.check_password_strength(pw)
        if err:
            print(err)
            continue
        if getpass.getpass("Ripeti la password: ") != pw:
            print("Le password non coincidono")
            continue
        return pw


def main():
    ap = argparse.ArgumentParser(description="Utenti della pagina allarmi")
    ap.add_argument("-c", "--config", default="/config/config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="crea un utente")
    a.add_argument("username")
    keys = [g[0] for g in auth.BUILTIN_GROUPS]
    a.add_argument("--group", "--role", dest="group", choices=keys, default="operator",
                   help="gruppo: " + ", ".join(f"{g[0]} = {g[1]}" for g in auth.BUILTIN_GROUPS))
    a.add_argument("--name", default="")
    a.add_argument("--random-password", action="store_true",
                   help="genera una password sicura e la stampa una volta sola (installazione automatica)")
    p = sub.add_parser("passwd", help="cambia la password di un utente")
    p.add_argument("username")
    sub.add_parser("list", help="elenca gli utenti")
    r = sub.add_parser("reset-2fa", help="toglie la doppia verifica a un utente (telefono perso)")
    r.add_argument("username")
    args = ap.parse_args()

    store = Store(Config(args.config).db)
    if args.cmd == "list":
        for u in store.list_users():
            print(f"{u['username']:20} {u['group_name']:18} {'2FA' if u['totp_enabled'] else '   '} "
                  f"{'attivo' if u['enabled'] else 'disattivato':12} ultimo accesso: {u['last_login'] or '-'}")
    elif args.cmd == "add":
        if store.get_user(username=args.username):
            sys.exit(f"L'utente {args.username} esiste già (usa: passwd {args.username})")
        pw = secrets.token_urlsafe(12) if args.random_password else ask_password()
        store.create_user(args.username, auth.hash_password(pw), args.group, args.name)
        print(f"Creato {args.username} (gruppo {store.get_group(key=args.group)['name']})")
        if args.random_password:
            print(f"Password: {pw}   (annotala e cambiala dal profilo dopo il primo accesso)")
    elif args.cmd == "passwd":
        u = store.get_user(username=args.username)
        if not u:
            sys.exit(f"Utente {args.username} non trovato")
        store.update_user(u["id"], pw_hash=auth.hash_password(ask_password()), enabled=1)
        print(f"Password di {args.username} aggiornata")
    elif args.cmd == "reset-2fa":
        u = store.get_user(username=args.username)
        if not u:
            sys.exit(f"Utente {args.username} non trovato")
        store.update_user(u["id"], totp_enabled=0, totp_secret=None, recovery=[])
        store.audit("console", "-", "2fa_azzerata", args.username)
        print(f"Doppia verifica tolta a {args.username}: al prossimo accesso la riconfigura")
    store.close()


if __name__ == "__main__":
    main()
