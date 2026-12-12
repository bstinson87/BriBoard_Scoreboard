# One-time: put this on GitHub (public)

1. On github.com: New repository -> name it `BriBoard_Scoreboard` -> **Public** -> don't add a README -> Create.
2. On your computer, in the unzipped folder:
   ```
   git init -b main
   git add -A
   git status            # confirm there is NO config_local.py and nothing with passwords in the list
   git commit -m "Initial release"
   git remote add origin https://github.com/Bstinson87/BriBoard_Scoreboard.git
   git push -u origin main
   git tag v1.0.0 && git push origin v1.0.0
   ```
3. (The repo path is already filled in: `Bstinson87/BriBoard_Scoreboard`.)
4. Per existing board, once: `git clone <repo url> ~/scoreboard_src` then
   `bash ~/scoreboard_src/migrate_existing.sh ~/Scoreboard <repo url>`
5. Later releases: edit `CHANGELOG.md`, then `tools/release.sh 1.1.0`.

Everything in the repo is code and defaults. Each board's own settings and logins live in `config_local.py` and
`~/.yahoo_scoreboard_tokens` on the board, and `.gitignore` keeps them out of git.
