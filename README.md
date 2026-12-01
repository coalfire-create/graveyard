# graveyard

[![tests](https://github.com/coalfire-create/graveyard/actions/workflows/test.yml/badge.svg)](https://github.com/coalfire-create/graveyard/actions/workflows/test.yml) ![deps](https://img.shields.io/badge/dependencies-0-brightgreen) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

**Search the code your project deleted, and find out why it died.**

Before you build that YAML loader, that retry helper, that cache: did someone already write it here, delete
it, and leave a reason? Code search only sees code that is alive. `git log -S` finds strings but not
"functions that were removed and never came back". graveyard indexes every function and class your history
buried, with the commit message that killed it and how long it lived.

```bash
pip install git+https://github.com/coalfire-create/graveyard
cd your-repo
graveyard index              # once; psf/requests (13 years) takes under a second
graveyard search "oauth"
graveyard why load_yaml
graveyard stats
```

On [psf/requests](https://github.com/psf/requests):

```
$ graveyard search oauth -n 1
⚰ filter_oauth_params  (requests/packages/oauthlib/oauth1/rfc5849/utils.py)  died 2012-11-27, alive 152 days
    no more oauth  — Kenneth Reitz, 4d06e4019
    https://github.com/psf/requests/commit/4d06e4019f3a

$ graveyard stats
1860 functions and classes buried in this history.

Biggest funerals (most definitions removed in one commit):
   676  2017-05-26  delete packages
   144  2012-12-17  remove all old tests
   105  2012-11-27  no more oauth
   103  2011-11-13  upstream urllib3
    97  2012-12-17  remove chardet

Came back from the dead:
  ⚰ response_handler  (tests/test_lowlevel.py)  died 2020-02-18, alive 280 days  · came back later
      Revert "#4965 fix: Accessing response.content twice removes forgets read error."  — Nate Prewitt
```

`graveyard why NAME` prints when it was born, when and why it died (the full commit message, with a link to
the pull request when the message names one), and the code it had.

## How it decides something died

It reads `git log -p` once, newest to oldest. A function or class is **dead** in a commit when its definition
line is removed and the same name is not added anywhere in that commit, so edits and moves between files are
not funerals. The older commit that added it gives its birth date. If a newer commit adds it back, it is
marked **came back later**.

Definitions are recognised in Python, JavaScript/TypeScript, Go, Rust, Ruby, Java and Kotlin by line
patterns. That is fast and works on any history, but it is not a parser: a definition split across lines or
an unusual style can be missed.

The index is a SQLite full-text database in `.git/graveyard.db`; nothing leaves your machine.

## 한국어 요약

"이거 누가 예전에 만들었다가 지우지 않았나?"를 찾아 주는 도구예요. 깃 기록 전체에서 삭제된 함수와 클래스를
모아, 이름·코드·커밋 메시지로 검색할 수 있게 해요. 언제 태어나 언제 왜 지워졌는지, 다시 살아났는지까지
보여 줘서 같은 실패를 반복하지 않게 해요.

## License

MIT. Author: Jeonghan Lee ([ORCID 0009-0002-3455-4776](https://orcid.org/0009-0002-3455-4776)).
