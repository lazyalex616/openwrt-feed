# OpenWrt 25.12.7 x86/64 软件源

这个个人软件源给使用 musl 和 apk 的 OpenWrt 25.12.7 x86/64 补充新版命令行工具和 LuCI 插件。升级这些软件时，路由器可以继续用原来的固件和官方依赖库。

## 添加软件源

在路由器上以 root 运行以下命令。先核对公钥文件的 SHA-256，再把它放进 apk 的信任目录。保留原有的官方源。

```sh
(
  set -e
  base=https://raw.githubusercontent.com/lazyalex616/openwrt-feed/feed
  key=$(mktemp)
  trap 'rm -f "$key"' EXIT
  wget -O "$key" "$base/openwrt-feed.pem"
  echo "fa4de1b41fbaf6cb41d3f84acbb0145ba8aebb261ebe48c87477589cf7792513  $key" | sha256sum -c -
  cp "$key" /etc/apk/keys/openwrt-feed.pem
  echo "$base/packages.adb" > /etc/apk/repositories.d/personal.list
  apk update
)
```

以 fping 为例，`apk policy fping` 可以查看各个源提供的版本。已经装过就运行 `apk upgrade fping`，第一次安装用 `apk add fping`。添加软件源不会自动给路由器设置定时任务。

## 收录范围

- 网络工具：curl 和 libcurl4、OpenSSH 客户端和服务端及配套工具、fping、iperf3 和 libiperf3、mtr 的两个版本、tcpdump、vnstat2 和 vnstati2。
- 系统工具：jq、jq-full、btop、smartmontools。smartmontools 和官方同为 7.5 时无需更换。
- LuCI：PushBot 和简体中文包、Argon 主题和配置兼容包及简体中文包。新版 Argon 把设置页放在主题里。
- MaoFan：maofan-data、luci-app-maofan、luci-theme-maofan、maofan-stun。编译时合入 [七项修改](maofan.txt)。

实际可安装的版本见 [feed 分支](../../tree/feed)。每组软件的 `.json` 文件记录上游版本和源码摘要，或 Git 提交号。对应的 `.tar.gz` 文件保留源码、编译配方和上游随附的许可声明。内核、内核模块、igc 驱动、OpenClash、AdGuard Home 和 Caddy 不在本源更新。

## 每日构建

[GitHub Actions](../../actions/workflows/feed.yml) 每天北京时间 00:17 检查上游。新版本用官方 SDK 编译，再装进一次性的 OpenWrt 虚拟机。测试会运行程序，检查 curl 能否访问 HTTPS、重启 sshd 后能否用密钥登录，以及 LuCI 能否返回插件页面。通过测试的包由独立任务签名，和签好名的 `packages.adb` 一起提交到 `feed` 分支。

如果某组编译或测试失败，Actions 会标红，源里继续提供这组上次通过测试的版本。第一次构建就失败的软件会暂时缺席。其他组可以照常发布。常规软件沿用官方包名，新版本从 `-r1` 起算，apk 会优先选择更高版本。

## 增加一个软件

1. 在 [packages.json](packages.json) 里按 fping 的格式加一行。键名是 SDK 的编译目标，五个值依次为 GitHub 仓库、配方相对路径、要发布的包名、起始版本、源码压缩包 SHA-256。多个包名用空格分开。
2. 在 [discover.py](discover.py) 里核对标签格式、文件名和源码校验方式。需要修改官方配方时，在 [build.py](build.py) 的 `recipe()` 里补上处理方法。
3. 在 [guest.py](guest.py) 里写运行检查，确认程序打印的版本和 APK 相符。LuCI 插件还要写明页面路径和页面里应出现的内容。
4. 在 Actions 的 **Daily APK feed → Run workflow** 里把 `only` 填成新增的键名。检查日志、`feed` 分支里的源码和包，再用测试机执行 `apk update` 和 `apk policy 包名`。同版本重跑时把 `force` 也填成键名。`broken` 用来故意让指定目标编译失败，验证旧包能否保留。
