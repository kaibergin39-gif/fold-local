"""Catch accidental outbound networking in the two Python entry points."""

import sys

HOST = "127.0.0.1"


def check_socket(event: str, args: tuple) -> None:
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if isinstance(address, tuple) and address[0] != HOST:
            raise PermissionError("Fold permits only loopback sockets.")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if args[0] not in (HOST, HOST.encode()):
            raise PermissionError("Fold does not resolve external hosts.")


def restrict_network() -> None:
    # Defense in depth for Python dependencies. Native code and other processes
    # are outside the scope of Python audit hooks.
    sys.addaudithook(check_socket)
