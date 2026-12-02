# Contributing to `agy-scoper`

Thanks for your interest in contributing to **Antigravity Project Scoper (`agy-scoper`)**!

## Development Principles
- **Zero external dependencies**: Keep `agy_scoper.py` pure Python 3.9+ standard library.
- **Zero hardcoding**: Never add hardcoded skill, plugin, or stack allowlists in Python. All classification and matching must stay metadata-driven or user-configurable via `~/.gemini/scoper.json`.
- **Safe by default**: Any filesystem mutation must require explicit consent and support atomic rollback/undo.

## Local Setup & Testing
1. Clone the repository:
   ```bash
   git clone https://github.com/Vinay7766/Scoper.git
   cd Scoper
   ```
2. Run the unit & CLI integration test suite:
   ```bash
   python -m unittest discover -s tests -v
   ```

## Submitting a Pull Request
1. Fork the repo and create a descriptive feature branch.
2. Add or update unit tests in `tests/test_agy_scoper.py` covering your change.
3. Ensure all tests pass locally on Python 3.9+.
4. Open a Pull Request using the PR template.
