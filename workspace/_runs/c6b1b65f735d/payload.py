import sys
import os
from collections import Counter

def main():
    if len(sys.argv) != 2:
        print("Usage: python logjudge.py <log_file_path>", file=sys.stderr)
        sys.exit(1)

    log_file_path = sys.argv[1]
    report_dir = "workspace"
    report_file_name = "incident_report.txt"
    report_path = os.path.join(report_dir, report_file_name)

    INCIDENT_KEYWORDS = [
        "error", "exception", "fail", "failure", "critical",
        "denied", "timeout", "rejected", "unauthorized"
    ]

    incident_counts = Counter()
    incident_examples = {}
    total_lines = 0

    try:
        with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                total_lines += 1
                stripped_line = line.strip()
                lower_stripped_line = stripped_line.lower()

                is_incident = False
                for keyword in INCIDENT_KEYWORDS:
                    if keyword in lower_stripped_line:
                        is_incident = True
                        break

                if is_incident:
                    incident_message = stripped_line
                    incident_counts[incident_message] += 1
                    if incident_message not in incident_examples:
                        incident_examples[incident_message] = line.strip()
    except FileNotFoundError:
        print(f"Error: Log file not found at '{log_file_path}'", file=sys.stderr)
        sys.exit(1)
    except PermissionError:
        print(f"Error: Permission denied to read log file at '{log_file_path}'", file=sys.stderr)
        sys.exit(1)
    except IOError as e:
        print(f"Error: An I/O error occurred while reading '{log_file_path}': {e}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(report_dir, exist_ok=True)

    try:
        with open(report_path, 'w', encoding='utf-8') as report_f:
            report_f.write("Incident Report\n\n")

            if not incident_counts:
                report_f.write("No incidents found.\n")
            else:
                sorted_incidents = incident_counts.most_common()

                for incident_message, count in sorted_incidents:
                    percentage = (count / total_lines) * 100 if total_lines > 0 else 0.0
                    example_line = incident_examples.get(incident_message, "N/A")

                    report_f.write(f'"{incident_message}"\n')
                    report_f.write(f"Count: {count}\n")
                    report_f.write(f"Percentage: {percentage:.2f}%\n")
                    report_f.write(f"Example: {example_line}\n\n")
    except IOError as e:
        print(f"Error: Could not write incident report to '{report_path}': {e}", file=sys.stderr)
        sys.exit(1)

    print(f"ARTIFACT: {report_path}")
    sys.exit(0)

if __name__ == "__main__":
    main()