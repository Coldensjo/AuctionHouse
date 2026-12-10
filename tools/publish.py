"""Publishing the built site to the gh-pages branch of a git remote, and restoring local state from it.

site/ is its own git checkout of gh-pages. Every publish replaces that branch's single commit
(commit --amend + force push), so many uploads a day do not grow the repository. Git only
uploads the files that changed. The remote is "publish_remote" in config.json: a bare repository
on the web server (ssh), whose post-receive hook puts the pushed site into the web root; empty means
this repository's own origin (GitHub Pages). A copy of state/ is published under _state/ as a backup
(the web server does not serve it); on a fresh machine restore_state() brings it back.
"""
import datetime, io, os, shutil, subprocess, tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# AH_SITE and AH_STATE move them elsewhere (the server's Blizzard build keeps its own)
SITE = os.environ.get("AH_SITE") or os.path.join(ROOT, "site")
STATE = os.environ.get("AH_STATE") or os.path.join(ROOT, "state")
BRANCH = "gh-pages"
BACKUP = "_state" # inside the published site

# On Windows every git call would otherwise open (and flash) its own console window when the sync runs hidden.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# ssh must fail rather than wait for a password or host key prompt nobody sees
GIT_ENV = {**os.environ, "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND") or "ssh -o BatchMode=yes -o ConnectTimeout=20"}

def git(*args, cwd=ROOT, check=True, binary=False):
	r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=not binary, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, env=GIT_ENV)
	if check and r.returncode:
		err = r.stderr.decode(errors="replace") if binary else r.stderr
		raise RuntimeError(f"git {' '.join(args)} failed: {err.strip()}")
	return r

def remote_url(remote=None):
	return remote or git("remote", "get-url", "origin").stdout.strip()

def ensure_site_repo(remote=None):
	"""Makes site/ a git checkout of gh-pages (without disturbing files already there), pushing to `remote`."""
	os.makedirs(SITE, exist_ok=True)
	if os.path.isdir(os.path.join(SITE, ".git")):
		url = remote_url(remote)
		if git("remote", "get-url", "origin", cwd=SITE, check=False).stdout.strip() != url: # the remote was changed
			git("remote", "remove", "origin", cwd=SITE, check=False)
			git("remote", "add", "origin", url, cwd=SITE)
		return
	git("init", "-q", "-b", BRANCH, cwd=SITE)
	git("remote", "add", "origin", remote_url(remote), cwd=SITE)
	# Start from the published branch if there is one, so the first push reuses its objects.
	if git("fetch", "-q", "--depth", "1", "origin", BRANCH, cwd=SITE, check=False).returncode == 0:
		git("reset", "-q", "--soft", "FETCH_HEAD", cwd=SITE)

def publish(remote=None):
	"""Commits site/ as the only commit of gh-pages and force-pushes it to `remote` (default: origin).
	Returns False if there was nothing new to upload."""
	ensure_site_repo(remote)
	git("add", "-A", cwd=SITE)
	has_head = git("rev-parse", "--verify", "-q", "HEAD", cwd=SITE, check=False).returncode == 0
	if has_head and git("diff", "--cached", "--quiet", cwd=SITE, check=False).returncode == 0:
		if pushed() == pushed_key(remote):
			return False
		push(remote) # committed, but not uploaded there yet (a failed push, or a new remote)
		return True
	msg = f"Auction data {datetime.datetime.now():%Y-%m-%d %H:%M}"
	if has_head:
		git("commit", "-q", "--amend", "-m", msg, cwd=SITE)
	else:
		git("commit", "-q", "-m", msg, cwd=SITE)
	push(remote)
	# The replaced commits are unreachable now; drop them so site/.git stays small.
	git("reflog", "expire", "--expire=now", "--all", cwd=SITE, check=False)
	git("gc", "-q", "--prune=now", cwd=SITE, check=False)
	return True

# Remote and commit of the last successful push, so a commit that was not uploaded is pushed next time
PUSHED = os.path.join(SITE, ".git", "pushed")

def pushed_key(remote=None):
	return remote_url(remote) + " " + git("rev-parse", "HEAD", cwd=SITE).stdout.strip()

def pushed():
	try:
		with open(PUSHED, encoding="utf-8") as f:
			return f.read().strip()
	except OSError:
		return ""

def push(remote=None):
	git("push", "-q", "--force", "origin", f"HEAD:{BRANCH}", cwd=SITE)
	with open(PUSHED, "w", encoding="utf-8") as f:
		f.write(pushed_key(remote))

def restore_state(remote=None):
	"""If state/ is empty (fresh clone), restores the archive, caches and icons from the published branch."""
	if os.path.isdir(os.path.join(STATE, "archive")):
		return False
	if git("fetch", "-q", "--depth", "1", remote_url(remote), BRANCH, check=False).returncode:
		return False
	tar = git("archive", "--format=tar", "FETCH_HEAD", binary=True, check=False)
	if tar.returncode:
		return False
	restored = False
	with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
		for m in t.getmembers():
			if not m.isfile():
				continue
			if m.name.startswith(BACKUP + "/"):
				dest = os.path.join(STATE, m.name[len(BACKUP) + 1:])
			elif m.name.startswith("icons/"):
				dest = os.path.join(STATE, m.name)
			else:
				continue
			if ".." in m.name.split("/"):
				continue
			os.makedirs(os.path.dirname(dest), exist_ok=True)
			with t.extractfile(m) as src, open(dest, "wb") as out:
				shutil.copyfileobj(src, out)
			restored = True
	return restored
