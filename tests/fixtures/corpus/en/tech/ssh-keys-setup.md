# Setting up SSH keys

SSH keys let you log in to a server without typing a login secret every time. A key is a pair: a private part that never leaves your computer, and a public part that you copy to the server.

## 1. Generate a key

```bash
ssh-keygen -t ed25519 -C "laptop 2025"
```

The ed25519 type is short and fast and is a good default. When asked, accept the default file name and choose a passphrase, which protects the private file if someone copies it.

## 2. Add it to ssh-agent

The agent keeps the unlocked key in memory so you type the passphrase only once per session.

```bash
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519
```

## 3. Copy the public key to the server

Only the public file, the one that ends in `.pub`, is ever shared.

```bash
ssh-copy-id -i ~/.ssh/id_ed25519.pub user@server.example.com
```

After this, `ssh user@server.example.com` should log you in directly.

## 4. Host aliases in ~/.ssh/config

```text
Host build
    HostName server.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519
```

Now `ssh build` is enough.

## Rules of thumb

- Never send the private file by email or chat, and never commit it to git.
- Use a separate key for each computer, so that one lost laptop can be removed from the servers without affecting the others.
- Set the permissions of the `~/.ssh` folder so that only you can read it.
