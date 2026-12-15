"""Clear, friendly messages when something fails.

People see what happened in plain words and what to do next, worded for who they are:
* students are told to try again or tell a parent;
* parents are told the admin knows, when a report was made;
* admins are pointed to Admin > Error log, where the technical detail is kept.
Raw error text (exception messages, server replies, stack traces) never reaches a page; it goes into the error report."""
import socket, ssl, traceback, urllib.error


class Problem(Exception):
    """A failure that already has a plain explanation. 'detail' is the technical part, for the error report."""
    def __init__(self, plain, detail=""):
        super().__init__(plain); self.plain = plain; self.detail = detail


def why(e, service="the service"):
    """What went wrong, in plain words, for any exception."""
    if isinstance(e, Problem): return e.plain
    name = type(e).__name__; text = str(e).lower()
    if isinstance(e, urllib.error.HTTPError) or name == "HTTPError":
        code = getattr(e, "code", 0) or 0
        if code in (401, 403): return f"{service[0].upper() + service[1:]} refused the key or sign-in."
        if code == 404: return f"{service[0].upper() + service[1:]} couldn't find what the portal asked for."
        if code == 429: return f"{service[0].upper() + service[1:]} is busy or a limit was reached. Try again later."
        if code >= 500: return f"{service[0].upper() + service[1:]} is having problems at the moment. Try again later."
        return f"{service[0].upper() + service[1:]} didn't accept the request."
    if isinstance(e, socket.gaierror) or "name or service not known" in text or "getaddrinfo" in text or "nodename nor servname" in text:
        return "The server name couldn't be found. Check it's typed correctly and that this laptop is online."
    if isinstance(e, ConnectionRefusedError) or "connection refused" in text:
        return "The server refused the connection. Check the port number and that the service is switched on."
    if isinstance(e, (socket.timeout, TimeoutError)) or "timed out" in text:
        return "The server didn't answer in time. Check it's switched on and can be reached from this laptop."
    if isinstance(e, ssl.SSLError) or "certificate" in text:
        return "A secure connection couldn't be made: the server's certificate wasn't accepted."
    if isinstance(e, urllib.error.URLError) or isinstance(e, ConnectionError) or "network is unreachable" in text:
        return f"This laptop couldn't reach {service}. Check the internet connection."
    if "authentication" in name.lower() or "530" in text[:5] or "login incorrect" in text or "password" in text and "wrong" in text:
        return "The username or password was refused."
    if isinstance(e, PermissionError): return "The portal isn't allowed to write there. Check the folder's permissions."
    if isinstance(e, OSError) and getattr(e, "errno", None) == 28: return "There isn't enough free space."
    return "Something unexpected went wrong."


def details(e):
    """The technical part of an exception, for an error report."""
    if isinstance(e, Problem) and e.detail: return e.detail + "\n\n" + "".join(traceback.format_exception(type(e), e, e.__traceback__))
    if isinstance(e, BaseException): return "".join(traceback.format_exception(type(e), e, e.__traceback__))
    return str(e)


def role(user, caps):
    if user is None: return "anon"
    if "admin" in caps or "audit" in caps: return "admin"
    if "parent" in caps: return "parent"
    return "student"


def for_role(plain, who, reported=False):
    """Adds what to do next, worded for the person: admins are pointed at the technical detail, others are reassured."""
    plain = plain.rstrip()
    if not plain.endswith((".", "!", "?")): plain += "."
    if who == "admin": return plain + (" The technical details are in Admin > Error log." if reported else "")
    if who == "parent": return plain + (" The admin has been told." if reported else "")
    if who == "student": return plain + " If it keeps happening, tell a parent."
    return plain
