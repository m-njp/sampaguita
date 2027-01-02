def website(arguments):
    if arguments == ["--check"]:
        from sampaguita.website.freshness import check

        check()
    elif arguments == ["--read"]:
        from sampaguita.model.localLlm import LocalServer
        from sampaguita.website.caseReadings import read_all

        with LocalServer() as server:
            for name, reading in read_all(server).items():
                print(f"{name}: {len(reading['rows'])} accounts in {reading['seconds']} s, left open: {len(reading['refused'])}")
    elif not arguments:
        from sampaguita.website.siteData import write_all

        print(f"Wrote {len(write_all())} files to website/src/data. Look at them: npm --prefix website run dev")
    else:
        raise SystemExit("usage: run.py website [--read|--check]")
