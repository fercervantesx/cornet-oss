#!/bin/zsh
# Put this Mac back to "never ran Cornet" so the onboarding plays again.
# Settings and models are moved to ~/Desktop/cornet-backup, not deleted.
# Add --full to also remove /Applications/Cornet.app.
osascript -e 'quit app "Cornet"' 2>/dev/null; sleep 2
tccutil reset All com.example.cornet
backup=~/Desktop/cornet-backup; mkdir -p $backup
mv ~/Library/Application\ Support/Cornet $backup/ 2>/dev/null
mv ~/Library/Preferences/com.example.cornet.plist $backup/ 2>/dev/null
rm -rf ~/Library/Caches/com.example.cornet ~/Library/Caches/Cornet ~/Library/HTTPStorages/com.example.cornet
while security delete-generic-password -s Cornet >/dev/null 2>&1; do :; done
claude mcp remove cornet -s user 2>/dev/null
rm -rf ~/.cornet ~/.claude/skills/cornet-away
[[ $1 == --full ]] && rm -rf /Applications/Cornet.app
echo "Cornet reset. Backup in $backup. Turn off 'Open at login' in System Settings > General > Login Items if it is listed."
