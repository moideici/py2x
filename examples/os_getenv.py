import os


def main() -> None:
    print(os.getenv("PATH") is not None)


if __name__ == "__main__":
    main()
