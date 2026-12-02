# Homebrew formula for CalWeave. This repository is its own tap:
#   brew tap francoisharmse/calweave https://github.com/francoisharmse/calweave
#   brew install francoisharmse/calweave/calweave
# The release workflow (.github/workflows/release.yml) rewrites url and sha256 for
# each v* tag and writes the bottle block (root_url, rebuild, sha256 per OS) with
# brew bottle --merge --write. Do not edit the bottle block by hand.
class Calweave < Formula
  include Language::Python::Virtualenv

  desc "One local, read-only week view of all your calendars on macOS"
  homepage "https://github.com/francoisharmse/calweave"
  url "https://github.com/francoisharmse/calweave/archive/refs/tags/v0.0.15.tar.gz"
  sha256 "706acda0f0e496460924fd207329d428ed2929ced1bd1198aba833a1e36251a3"
  license "MIT"

  bottle do
    root_url "https://github.com/francoisharmse/calweave/releases/download/v0.0.15"
    sha256 cellar: :any, arm64_sequoia: "1a7416ed23f4674a600c0c991a621befe0961a40b5c39c79da713c678ee00817"
  end


  depends_on :macos
  depends_on "python@3.13"

  resource "PyYAML" do
    url "https://files.pythonhosted.org/packages/76/b8/c0b780928e2fb1c87e9e375818c6f121da2398b071012d1747be300b83f4/pyyaml-6.0.4.tar.gz"
    sha256 "e24bf71af8a432d7808fabff134d38dfe16d3cbb41f2873bb4b1e42422de0a1a"
  end

  resource "bottle" do
    url "https://files.pythonhosted.org/packages/cb/b3/cf9aa592b30d1cea2de9da692a527666df4ede5d6839cbc8b9ccd395bb76/bottle-0.13.5.tar.gz"
    sha256 "1c19bde4f7a8ec51d797cc01686c2f410d7d9cba694b000a1e99d1facf9d548f"
  end

  resource "click" do
    url "https://files.pythonhosted.org/packages/45/37/edbf1b0707709013c0cf2e8317e03d97ed29bf4cac709fe328904ae92a38/click-8.5.1.tar.gz"
    sha256 "9bbfada76703fd1d784b83eea012e3e8c6a001a876543ef104fa56aaaeb072b4"
  end

  resource "icalendar" do
    url "https://files.pythonhosted.org/packages/9d/2d/db155eaa6ffe65b370b9899a69ac67cd439a33a9e9610327cef1ffaac86e/icalendar-7.3.2.tar.gz"
    sha256 "f15380927aed4318860e001c03b543c48578c73aec46e2d384c5d0802082b808"
  end

  resource "pyobjc-core" do
    url "https://files.pythonhosted.org/packages/36/5f/b14b6b66a38f628af7a0983728f8d7360f17b68075bcd86631872aa7bb71/pyobjc_core-13.1.tar.gz"
    sha256 "fd73c9020389c325d2045992134a8d89f8f554b46084c8ff36fe05a54bc9996e"
  end

  resource "pyobjc-framework-ApplicationServices" do
    url "https://files.pythonhosted.org/packages/8c/8c/6f3dbf13629bde36e0a12d1885c938fa6b5c3bbf5ab656c89c7c0a261bcd/pyobjc_framework_applicationservices-13.1.tar.gz"
    sha256 "efb69395fafc2014602ffc76f942625d473e685d7f7cc2e38a800e5bcbff5169"
  end

  resource "pyobjc-framework-Cocoa" do
    url "https://files.pythonhosted.org/packages/8d/f9/20f550e334092a7e762fc9a9e8214ea4750b622c08b594c20782910daa31/pyobjc_framework_cocoa-13.1.tar.gz"
    sha256 "2f373dedbfffc236ed2f6278b45ea5f053940e621a486b2e9f4d23a06b06ba22"
  end

  resource "pyobjc-framework-CoreText" do
    url "https://files.pythonhosted.org/packages/fc/28/dcb35a9eacc724862bd3b3c2458ab8bcb7ff740492efe0b2eef385426b49/pyobjc_framework_coretext-13.1.tar.gz"
    sha256 "9f5fbf067ad6990c178d79b888ed6da0ed7547c428f589ab3d905e1bca1f5d09"
  end

  resource "pyobjc-framework-EventKit" do
    url "https://files.pythonhosted.org/packages/7f/f9/e783d5e1586aaf4c89941170a55a0225c80fb83251534ddd4688079f9add/pyobjc_framework_eventkit-13.1.tar.gz"
    sha256 "7d4f726e2db8bc992dc2990176fb16d23a48a94a479cd95db17a791b641026ea"
  end

  resource "pyobjc-framework-Quartz" do
    url "https://files.pythonhosted.org/packages/76/07/8593e98a622f08b80b0d7622d1598be25ccdb506fce1bb38f5d46a2e6aec/pyobjc_framework_quartz-13.1.tar.gz"
    sha256 "08ac31f4193e8f433cadc53d4e3681cc39021c5846de75424a317e51d20885b1"
  end

  resource "proxy-tools" do
    url "https://files.pythonhosted.org/packages/f2/cf/77d3e19b7fabd03895caca7857ef51e4c409e0ca6b37ee6e9f7daa50b642/proxy_tools-0.1.0.tar.gz"
    sha256 "ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010"
  end

  resource "pyobjc-framework-Security" do
    url "https://files.pythonhosted.org/packages/66/6f/1649b7e0a80badecbe659cdb4bd5dc64716211dd359a296e4e77300a10a6/pyobjc_framework_security-13.1.tar.gz"
    sha256 "69e1eeadf65888a12e874290a1fc9d856aa61316fb12ac12586ea71e7eaa1137"
  end

  resource "pyobjc-framework-UniformTypeIdentifiers" do
    url "https://files.pythonhosted.org/packages/c0/e7/bec848be91687c4beb3512b3b334448a164948db28b237719927ee63de1e/pyobjc_framework_uniformtypeidentifiers-13.1.tar.gz"
    sha256 "a2d8c9e94528dda9e6b95b1a1fd407c8ce33092b5ed7df869a634cdb82889d1a"
  end

  resource "pyobjc-framework-WebKit" do
    url "https://files.pythonhosted.org/packages/53/31/d14f9ce1d181689149ecf9a642388babbe18cda0441d5b664a54384eb01e/pyobjc_framework_webkit-13.1.tar.gz"
    sha256 "39b49423b237edf81c08d419095e3c40ca90641c57a88bf00488e52687e4a1f5"
  end

  resource "python-dateutil" do
    url "https://files.pythonhosted.org/packages/66/c0/0c8b6ad9f17a802ee498c46e004a0eb49bc148f2fd230864601a86dcf6db/python-dateutil-2.9.0.post0.tar.gz"
    sha256 "37dd54208da7e1cd875388217d5e00ebd4179249f90fb72437e91a35459a0ad3"
  end

  resource "pywebview" do
    url "https://files.pythonhosted.org/packages/59/4a/05307135dafba67778669d194bd1a3822a7685ec9ee8a6d7e70856c1a551/pywebview-6.2.1.tar.gz"
    sha256 "71b7136752e40824655304d938efb62014218d1a90bd8e87e1cbdb1ce9c466af"
  end

  resource "recurring-ical-events" do
    url "https://files.pythonhosted.org/packages/b9/f5/898abd8fbb25766ec6cb17b244730ebf192f47963c71eeacd61aadd903a1/recurring_ical_events-3.8.2.tar.gz"
    sha256 "e731af31d0b7dec5cd47a1defacd8549e2f36fab1c1995e8b9f042822a0acf8e"
  end

  resource "rumps" do
    url "https://files.pythonhosted.org/packages/b2/e2/2e6a47951290bd1a2831dcc50aec4b25d104c0cf00e8b7868cbd29cf3bfe/rumps-0.4.0.tar.gz"
    sha256 "17fb33c21b54b1e25db0d71d1d793dc19dc3c0b7d8c79dc6d833d0cffc8b1596"
  end

  resource "six" do
    url "https://files.pythonhosted.org/packages/94/e7/b2c673351809dca68a0e064b6af791aa332cf192da575fd474ed7d6f16a2/six-1.17.0.tar.gz"
    sha256 "ff70335d468e7eb6ec65b95b99d3a2836546063f63acc5171de367e834932a81"
  end

  resource "typing_extensions" do
    url "https://files.pythonhosted.org/packages/f6/cc/6253133b5bb138fc3306cebfbda2c520f545d36b5be2c7255cc528bb45d6/typing_extensions-4.16.0.tar.gz"
    sha256 "dc983d19a509c94dba722ee6abd33940f7c05a89e243c47e907eb4db6f1a43e5"
  end

  resource "tzdata" do
    url "https://files.pythonhosted.org/packages/7a/29/6a1391d31cd00ff9e927215a224a880e1e84e826b64ba80a499e51c074d8/tzdata-2026.6.tar.gz"
    sha256 "85d2cd9c09f81f0bb29db27759fc83af4f1e620efb814f8c5bf8b4cc4feece6d"
  end

  resource "x-wr-timezone" do
    url "https://files.pythonhosted.org/packages/79/2b/8ae5f59ab852c8fe32dd37c1aa058eb98aca118fec2d3af5c3cd56fffb7b/x_wr_timezone-2.0.1.tar.gz"
    sha256 "9166c40e6ffd4c0edebabc354e1a1e2cffc1bb473f88007694793757685cc8c3"
  end

  def install
    # pyobjc resources compile C extensions; they must build against the CLT SDK,
    # not whatever Xcode beta xcode-select happens to point at
    clt = "/Library/Developer/CommandLineTools"
    ENV["DEVELOPER_DIR"] = clt if File.directory?(clt)
    virtualenv_install_with_resources

    # the code locates its web assets relative to its own files (site-packages here)
    site = libexec/Language::Python.site_packages("python3.13")
    site.install "dashboard.html", "help.html", "config.example.yaml"
    if File.directory?("assets")
      (site/"assets").mkpath
      (site/"assets").install Dir["assets/*"]
    end
  end

  def caveats
    <<~EOS
      To build and start the menu bar app (dashboard server, starts at login):
        calweave-app install

      On first run macOS asks for Calendar access and Accessibility for
      "CalWeave" - grant both if you use browser calendars.

      Or run the dashboard only, without the app:
        calweave --serve   then open http://127.0.0.1:8765/

      Update:
        brew upgrade francoisharmse/calweave/calweave
        launchctl kickstart -k gui/$(id -u)/local.calendar-agenda.app

      To fully uninstall, IN THIS ORDER (brew uninstall removes the calweave-app
      command, but not the app or its login item):
        calweave-app uninstall --remove-app
        brew uninstall francoisharmse/calweave/calweave
        brew untap francoisharmse/calweave

      Already ran brew uninstall first? Remove the app and login item with:
        bash "$HOME/Library/Application Support/CalendarAgenda/uninstall-calweave.sh" --remove-app
    EOS
  end

  test do
    assert_match "consolidated agenda", shell_output("#{bin}/calendar-agenda --help 2>&1")
  end
end