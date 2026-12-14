## Git & Branch Workflow
- **`main` is protected:** Direct pushes to `main` are blocked.
- **Feature branches:** Create a separate branch for all changes (`git checkout -b feat/<feature-name>` or `fix/<issue>`).
- **Pull Requests:** Push your branch (`git push -u origin <branch-name>`) and open a Pull Request into `main`. Approvals are set to `0`, so you can merge your own PR once tested.
