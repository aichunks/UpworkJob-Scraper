#!/usr/bin/env bash

if [ -z "$1" ]; then
  echo "Usage: ./sync.sh \"commit message\"" >&2
  exit 1
fi

set -e

COMMIT_MESSAGE="$1"

rsync -r * /media/parmpal/Data/Codes/MyCodes/UPworkJobScrapper/
rsync -r .gitignore /media/parmpal/Data/Codes/MyCodes/UPworkJobScrapper/
cd /home/parmpal/
sh GitParmpal.sh
cd /media/parmpal/Data/Codes/MyCodes/UPworkJobScrapper/
git add .
git commit -m "$COMMIT_MESSAGE"
git push -u origin main

