# Bash scripting notes

## The first lines

```bash
#!/usr/bin/env bash
set -euo pipefail
```

The shebang chooses the interpreter. `set -euo pipefail` makes the script safer: `-e` stops at the first failing command, `-u` treats unset variables as errors, and `pipefail` makes a pipeline fail if any part of it fails.

## Variables and quoting

```bash
name="data backup"
echo "Starting $name"
```

Always put double quotes around variables. Without quotes, a value with spaces is split into several words. Single quotes print the text exactly, without expanding anything.

## if and for

```bash
if [[ -d "$dir" ]]; then
  echo "found"
fi

for file in *.csv; do
  echo "processing $file"
done
```

## Functions and exit codes

```bash
log() {
  echo "[$(date +%H:%M:%S)] $*"
}
```

Every command returns an exit code: 0 means success and anything else means failure. `$?` holds the code of the last command, and `exit 1` ends the script with an error.

## Example: a dated backup

```bash
#!/usr/bin/env bash
set -euo pipefail

src="$HOME/projects"
dest="$HOME/backups"
stamp=$(date +%Y-%m-%d)

mkdir -p "$dest"
cp -r "$src" "$dest/projects-$stamp"
echo "Backup written to $dest/projects-$stamp"
```

Running the script twice on the same day copies into the same folder, so a real script should check first whether the target already exists.
