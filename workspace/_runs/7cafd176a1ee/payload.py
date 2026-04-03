# spark_candidate_strategy: defensive
def _main():
    PROJECT MEMORY (use as constraints/patterns only if relevant):
    [RULES]
    - Always use relative paths inside WORKSPACE_DIR. Never use absolute paths.
    STRATEGY: DEFENSIVE. Validate inputs. Handle errors. Always print a visible output.
    USER PROMPT:
    Write Python that prints hello
    print('OK')

if __name__ == '__main__':
    _main()
