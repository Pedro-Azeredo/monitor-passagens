# Monitor de passagens

Procura passagens de ida e volta a cada 2 horas, inclusive de madrugada, guarda o histórico
e manda email com gráfico quando acha um preço muito bom. O painel fica na sua rede Tailscale.

## Instalar no Pop!_OS

    git clone git@github.com:Pedro-Azeredo/monitor-passagens.git ~/monitor-passagens
    cd ~/monitor-passagens
    ./instalar.sh

Se o servidor ainda não tem acesso a este repositório, crie uma chave só de leitura para ele:

    ssh-keygen -t ed25519 -N "" -f ~/.ssh/monitor-passagens -C pop-os
    cat ~/.ssh/monitor-passagens.pub

Cole a linha em https://github.com/Pedro-Azeredo/monitor-passagens/settings/keys (sem marcar "Allow write access") e clone assim:

    git clone -c core.sshCommand="ssh -i ~/.ssh/monitor-passagens -o IdentitiesOnly=yes" \
      git@github.com:Pedro-Azeredo/monitor-passagens.git ~/monitor-passagens

Não usa root (só pode pedir sudo para manter os serviços ligados sem login).
Para ver o painel antes de ter as chaves, com preços simulados:

    cd ~/.local/opt/passagens && ./venv/bin/python -m passagens demo --host "$(tailscale ip -4)" --porta 8091

## Chaves

| O quê | Onde | Precisa? |
|---|---|---|
| SerpApi (Google Flights) | https://serpapi.com/users/sign_up | Sim. O plano gratuito tem 250 buscas por mês |
| Senha de app do Gmail | https://myaccount.google.com/apppasswords (exige verificação em duas etapas) | Sim, para os emails |
| Travelpayouts | https://www.travelpayouts.com, entrando no programa Aviasales | Sim. Gratuito; é o radar que olha todas as rotas a cada 2 horas |

Para trocar uma chave: `~/.local/opt/passagens/configurar.sh`.
Elas ficam em `~/.config/passagens/segredos.env`, legível só por você, e nunca aparecem no painel.

## Como ele decide

A cada 2 horas (0h20, 2h20, 4h20...):

1. **Radar** (Travelpayouts, grátis): todas as rotas e datas, com preços que outras pessoas viram nas últimas 48 horas.
2. **Promoções do Google** (SerpApi): uma consulta cobre todas as origens e destinos e já diz a média de preço. No plano gratuito, a cada 6 horas; com 25 ou mais consultas por dia, em toda rodada.
3. **Confirmação** (SerpApi): só quando há sinal de queda. Traz o preço ao vivo, a faixa normal e o histórico das mesmas datas.
4. **Calendário** (SerpApi): varre até 200 dias de ida com o que sobrar da cota do dia.
5. **Blogs**: avisa promoções publicadas no Passageiro de Primeira e no Pontos pra Voar que citem seus destinos.
6. **Buser**: ônibus e avião Rio-São Paulo na véspera da ida e no dia seguinte à volta. Se ainda não está à venda, usa a mediana recente e marca como estimativa.

Rota que não tem preço de nenhuma fonte ganha uma varredura extra, uma única vez.
O botão **Conferir voo e bagagem** do painel gasta até 3 consultas: ida, volta e quem vende.

Se aparecer um sinal forte e a cota do dia tiver acabado, ele avisa mesmo assim, dizendo que o preço não foi confirmado.

Avisa se **qualquer** uma valer (tudo ajustável no painel):

- o preço está dentro do teto que você definiu para o destino;
- está 15% abaixo da média que o Google informa para aquela viagem;
- está 5% abaixo da faixa que o Google considera normal nessas datas;
- está 15% abaixo do melhor preço comum da rota em 30 dias (precisa de 8 dias de histórico).

A mesma rota só gera outro aviso em 10 dias se cair mais 5%. Tempo de voo e escalas nunca bloqueiam.
As consultas são divididas pelos dias até o plano renovar, então o saldo não acaba no meio do mês.

Se uma fonte falhar três vezes seguidas, chega um email.

## Dia a dia

    systemctl --user list-timers passagens-busca.timer   # próxima busca
    journalctl --user -u passagens-busca -n 50           # o que aconteceu
    systemctl --user start passagens-busca               # buscar agora
    ~/.local/opt/passagens/venv/bin/python -m unittest discover ~/.local/opt/passagens/tests

Endereço e porta do painel: `~/.config/passagens/painel.env` (depois, `systemctl --user restart passagens-painel`).
O painel não tem senha: quem está na sua tailnet consegue abrir. Não o publique com Tailscale Funnel.

Histórico: `~/.local/share/passagens/passagens.db` (SQLite). Para backup, use `sqlite3 passagens.db ".backup copia.db"`.

## Endereço curto

    ~/.local/opt/passagens/atalho.sh             # http://pop-os (o nome atual da máquina)
    ~/.local/opt/passagens/atalho.sh passagens   # http://passagens (renomeia a máquina no Tailscale)

Precisa do MagicDNS ligado em https://login.tailscale.com/admin/dns. Para desfazer: `sudo tailscale serve --http=80 off`.

## Atualizações

Aos 5 minutos de cada hora o servidor faz `git pull`. Se veio algo novo, roda os testes e só instala se passarem.
Se falhar três vezes seguidas, chega um email. Para atualizar na hora:

    ~/.local/opt/passagens/atualizar.sh

Não edite arquivos dentro de `~/monitor-passagens` no servidor: o `git pull` para se houver conflito.
Chaves, regras, destinos e histórico ficam fora do repositório e nunca vão para o GitHub.

Bandeiras: [flag-icons](https://github.com/lipis/flag-icons) (MIT). Fonte: Overpass (OFL).
