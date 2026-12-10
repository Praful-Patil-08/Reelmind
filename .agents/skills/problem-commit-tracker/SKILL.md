---
name: problem-commit-tracker
description: >-
  Use whenever a major bug or feature problem is solved and the user wants to
  document, stage, commit, and push resolved issues to GitHub one by one at
  ~30-second intervals with problem-focused commit messages.
---

# Problem Commit Tracker

Commits resolved problems cleanly—one logical fix per commit—so the repository
history reads like a clear engineering changelog of problems solved.

## Procedure

1. **Audit changed files first (`git status --short`):**
   - Never stage personal data (`data/`, `knowledge/`, `.env*`, credentials, or
     notebook outputs).
   - Group modified and untracked files by the **specific problem** they solve.
2. **Verify before committing:**
   - Run relevant unit tests or syntax checks (`node --check`, `unittest`) so no
     broken code enters git history.
3. **Commit one problem at a time:**
   - Stage only the files belonging to that single problem (`git add <files>`).
   - Use a clear problem-solving commit message:
     `<type>(<scope>): <what problem was solved>`
     Example: `fix(audio): decode audio via ffmpeg to resolve PyAV metadata_errors crash`
4. **Pace sequential commits (~30 seconds apart):**
   - When committing multiple backlog fixes sequentially, wait ~30 seconds
     between commits (using the agent `schedule` timer, not shell `sleep`).
5. **Push to GitHub:**
   - Once all planned commits are created and verified, push the branch to the
     configured remote (`git push origin <branch>`) when authorized by the user.
