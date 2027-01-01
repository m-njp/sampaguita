def website(arguments):
    if arguments == ["--check"]:
        from sampaguita.website.freshness import check

        check()
    elif not arguments:
        from sampaguita.website.siteData import write_all

        print(f"Wrote {len(write_all())} files to website/src/data. Look at them: npm --prefix website run dev")
    else:
        raise SystemExit("usage: run.py website [--check]")
