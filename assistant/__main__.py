from .local_only import restrict_network


def main():
    restrict_network()
    import uvicorn
    from .api import HOST, PORT, app

    uvicorn.run(
        app, host=HOST, port=PORT, proxy_headers=False, access_log=False,
        timeout_graceful_shutdown=3, server_header=False,
    )


if __name__ == "__main__":
    main()
