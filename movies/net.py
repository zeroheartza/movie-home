"""HTTP GET แบบบังคับ IPv4 (บางเครื่อง IPv6 ต่อไม่ได้ ถ้าปล่อยให้ลอง IPv6 ก่อนจะค้าง ~20 วิ/ครั้ง)"""
import http.client
import socket
import urllib.request

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'


def _create_ipv4_connection(address, timeout=None, source_address=None):
    host, port = address
    ip = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    return socket.create_connection((ip, port), timeout, source_address)


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # HTTPConnection.__init__ ตั้ง _create_connection เป็น instance attribute จึงต้องทับตรงนี้
        self._create_connection = _create_ipv4_connection


class _IPv4HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_IPv4HTTPSConnection, req)


_opener = urllib.request.build_opener(_IPv4HTTPSHandler)


def get(url, timeout=20, headers=None):
    """คืน (bytes, url สุดท้ายหลัง redirect)"""
    req = urllib.request.Request(url, headers={'User-Agent': UA, **(headers or {})})
    with _opener.open(req, timeout=timeout) as r:
        return r.read(), r.geturl()
