"""Fill the <<PLACEHOLDERS>> in infra/ templates and write ready-to-run copies.

The templates in infra/snowflake and infra/aws stay generic in git. Filled copies
go to infra/.rendered/ (gitignored), so account-specific values are never committed.

Usage:
    python3 infra/render.py --aws-account-id 123456789012
    # after running 03_storage_integration.sql, add the two values from DESC INTEGRATION:
    python3 infra/render.py --aws-account-id 123456789012 \
        --iam-user-arn arn:aws:iam::999999999999:user/abc-s-sgsg0000 \
        --external-id ABC12345_SFCRole=1_abcdefg=
"""

import argparse
import re
import sys
from pathlib import Path

INFRA_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = INFRA_DIR / ".rendered"
TEMPLATES = sorted([*INFRA_DIR.glob("snowflake/*.sql"), *INFRA_DIR.glob("aws/*.json")])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--aws-account-id", required=True, help="12-digit AWS account ID")
    parser.add_argument("--iam-user-arn", help="STORAGE_AWS_IAM_USER_ARN from DESC INTEGRATION")
    parser.add_argument("--external-id", help="STORAGE_AWS_EXTERNAL_ID from DESC INTEGRATION")
    parser.add_argument("--github-repo", help="owner/name of the GitHub repo allowed to upload")
    parser.add_argument(
        "--github-sub-prefix",
        help="the repo's OIDC subject prefix, from: gh api repos/OWNER/NAME/actions/oidc/customization/sub "
        "(repos with immutable subjects send e.g. repo:owner@123/name@456 instead of repo:owner/name)",
    )
    args = parser.parse_args()

    if not re.fullmatch(r"\d{12}", args.aws_account_id):
        parser.error("--aws-account-id must be exactly 12 digits")

    values = {
        "AWS_ACCOUNT_ID": args.aws_account_id,
        "STORAGE_AWS_IAM_USER_ARN": args.iam_user_arn,
        "STORAGE_AWS_EXTERNAL_ID": args.external_id,
        "GITHUB_REPO": args.github_repo,
        "GITHUB_SUB_PREFIX": args.github_sub_prefix or (f"repo:{args.github_repo}" if args.github_repo else None),
    }

    for template in TEMPLATES:
        text = template.read_text()
        for key, value in values.items():
            if value:
                text = text.replace(f"<<{key}>>", value)
        out_path = OUTPUT_DIR / template.relative_to(INFRA_DIR)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text)

        left = sorted(set(re.findall(r"<<([A-Z_]+)>>", text)))
        note = f"  (still needs: {', '.join(left)})" if left else ""
        print(f"{out_path.relative_to(INFRA_DIR.parent)}{note}")

    if not TEMPLATES:
        sys.exit("No templates found")


if __name__ == "__main__":
    main()
