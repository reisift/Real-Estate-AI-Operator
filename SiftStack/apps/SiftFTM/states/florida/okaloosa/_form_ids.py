import re
import urllib.request

html = urllib.request.urlopen("https://clerkapps.okaloosaclerk.com/ClerkQuest/", timeout=30).read().decode("utf-8", "replace")
ids = re.findall(r'id="([^"]+)"', html)
names = list(dict.fromkeys(re.findall(r'name="([^"]+)"', html)))
print("IDS")
print("\n".join(ids))
print("NAMES")
print("\n".join(names))
