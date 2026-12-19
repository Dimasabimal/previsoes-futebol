# Fonte complementar de remates e cantos

O Streamlit consulta primeiro a Football-Data.org e depois o open-matchday. Para previsões de remates, remates à baliza e cantos em que essas fontes não tenham dados suficientes, pode consultar a [PitchAPI](https://pitchapi.dev/docs/matches).

1. Gerar uma [chave da PitchAPI](https://pitchapi.dev/get-api-key) e adicionar aos **Secrets** da aplicação no Streamlit: `PITCHAPI_API_KEY = "a_chave"`. Não guardar a chave no GitHub nem partilhá-la no chat.
2. Após o deploy, abrir o site e clicar em **Verificar resultados concluídos**. Se a fonte fechar previsões, **Diagnóstico da última verificação** mostra quantas foram fechadas com PitchAPI.
3. Sem chave, sem dados, ou em caso de conflito no resultado, equipas ou estatísticas relevantes, mantém-se o comportamento anterior. Não é feita uma atualização se o jogo não for inequívoco, ou não for de tempo regulamentar.

Para usar a mesma fonte nas verificações agendadas que o projeto já tem, adicionar a mesma chave também em **GitHub → Settings → Secrets and variables → Actions → New repository secret**, com o nome `PITCHAPI_API_KEY`. O agendamento existente não é alterado. O passo pode ser verificado no histórico da rotina em **Actions**. A opção sem chave preserva as duas fontes existentes, e as previsões já concluídas não são reavaliadas.

Testes locais: `python -m unittest discover -s tests -p test_estatisticas_pitch.py`.
