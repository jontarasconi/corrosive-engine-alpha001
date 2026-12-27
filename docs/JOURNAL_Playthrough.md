# JOURNAL — Playthrough (Stage 2)

**Projeto:** Corrosive Engine  
**Início:** 2026-11-14  
**Responsável conceitual:** Betsy (Elisabeth, Designer de Produto)

## Por que este Journal

O Stage 2 é mais contrived que o Stage 1.  
Antes de reajustar World, GameMaster e demais eixos em função do Playthrough, priorizamos uma funcionalidade boa e estável do próprio Playthrough.  
Este Journal registra decisões, incrementos e o que permanece em aberto, para que o ajuste posterior seja consciente e mínimo.

## Estado atual (conceitos fechados)

- **RECOEF** como trinca funcional:  
  Relações (autor) + Condições mínimas (autor) + Efeitos possíveis (Progress propõe → GameMaster valida → World + notifica Cast).

- Flag nasce só de ação do Player (ou efeito já consolidado) e consolida-se por verossimilhança do GameMaster. Não fica pendente.

- Ciclo mínimo Flag → proposta → validação → commit está implementado e determinístico (Incremento 2).

- Condução opcional a ENDING / GAME_OVER está implementada (Incremento 3): só ocorre se o Módulo declarar Effect com `kind` especial e a Flag correspondente estiver consolidada. Caminho separado; não aborta Effects normais.

- Modifiers apenas em personagens, filhos de Flag. (Incremento 4 fechado: dois caminhos, commit só no Playthrough)

- Unlocks: trigger AND/OR com quantidade livre de Relations. Concretiza e torna-se permanente salvo GAME_OVER da run atual. Permanentes anteriores sobrevivem. (Incremento 5 fechado)

- POV informado ao GameMaster é exclusivamente do Jogador. (Incremento 4 fechado: pacote mínimo puro, já filtrado)

- Travas da LLM: sem Flag prévia não mata NPC, não aplica Modifier, não altera grafo de Flags/Progress.

Documentos de referência:  
- `bStorm_002.md`  
- `Playthrough_guia_minimo.md` (ótica DevOps)

## Próximo foco

Incrementos 1–5 do guia mínimo estão fechados, e o vertical slice (2026-11-28) fechou o circuito com o Stage 1.  
Ciclo Flag → Efeito → (opcional) fim de run + Modifiers + POV mínimo do Jogador + trigger de Unlock estão estáveis e determinísticos.  
Grupos de narração (Unknown calculado, Defined/atrás do escudo) separados e com sinal `do_not_narrate`.  
Qualquer reajuste amplo em World ou GameMaster só depois que o Playthrough central estiver consolidado.

## Registro de incrementos

*(a preencher conforme a implementação avança)*

### Incremento 1 — Flag + consolidação
- Status: fechado (2026-11-14)
- Notas: `Playthrough.py` (P maiúsculo) é o eixo do Stage 2. Modelo relacional: `Relation(id, subject, predicate, object)` é o molde. `Flag(id, source_action_id, relation_id)` só nasce se a Relação existe no Playthrough, ainda não foi consolidada, e o GameMaster confirmou verossimilhança; senão `None`. Não fica pendente. `consolidate_flag` (idempotente), `has_flag`, `flags_from_action`, `require_flag` (veto via `ActionDenied(WhyDeny.NO_FLAG)`). `Setting(playthrough, clock) -> dict` entrega `relations`, `flags` e `clock` para as camadas superiores lerem do mesmo lugar. Temporal (`valid_from`/`valid_until`) e flag_classes ficam como add-on depois. Stage 1 intacto; todos os kernels verdes. Sem Flag, efeito é vetado.

### Incremento 2 — RECOEF mínimo
- Status: fechado (2026-11-18)
- Notas: Ciclo mínimo Flag → proposta → validação → commit. Escolhas de formato mais simples:
  - Condition liga por `required_relation_id`. Cumprida quando existe Flag com aquele `relation_id`.
  - Effect é marcador (`id` + `payload`). Progress só propõe (`propose_effects` recebe `applied_effect_ids` para não repropôr).
  - GameMaster valida via `validate_effect` (reason estável: `"flag_consolidated"` / `"no_flag"`). Mesmo caminho para Proposal forçada.
  - Só `commit_approved_effect` escreve: adiciona id em `World.applied_effects` e notifica `Cast.notifications`. Idempotente.
  - RECOEF nunca escreve Flag nem Relation. Replay asserta que `flags` e `relations` permanecem iguais.
  - Módulo de teste dadaísta (1 Relation + 1 Condition + 1 Effect) vive no kernel de `Playthrough.py`.
  - Trilha observável: Proposal → EffectDecision (com motivo) → World/Cast commitados.
  - Stage 1 intacto. Determinismo: mesmo estado + mesma ação = mesmo resultado.

### Incremento 3 — Fim de run opcional
- Status: fechado (2026-11-18)
- Notas: Condução opcional a ENDING ou GAME_OVER. Escolhas de formato:
  - Declaração implícita: Effect com campo opcional `kind`. Valores reconhecidos: `"ENDING"` e `"GAME_OVER"`. Qualquer outro valor (ou `None`) é Effect normal.
  - Caminho separado: função pura `evaluate_run_end(playthrough, effects, applied_effect_ids) -> RunEndResult | None`. Devolve `RunEndResult(kind, effect_id)` somente se existe Effect com `kind` especial, a Flag da `required_relation_id` está consolidada, e o effect_id ainda não está em `applied_effect_ids`. Não chama `propose_effects` / `validate_effect` / `commit_approved_effect`.
  - `propose_effects` ignora Effects com `kind` especial, para que o caminho de fim não entre no ciclo normal.
  - Registro mínimo no World: `record_run_end(world, result) -> World` no GameMaster. Seta `World.run_end = result.kind` e adiciona o `effect_id` a `applied_effects`. Idempotente (se já registrado, devolve o mesmo World).
  - Ciclo RECOEF normal permanece intacto e pode gerar zero ou mais Effects. O passo de fim é chamado depois dos commits normais e não os aborta.
  - Sem soft lock, sem detecção de impossibilidade, sem geração automática de fim. Só conduz quando o Módulo declarou o Effect especial.
  - Teste de aceite no kernel de `Playthrough.py`: caso com Effect especial + Flag → resultado e registro em `World.run_end`; caso sem Effect especial → `None`; ambos coexistem no mesmo teste; Effects normais continuam; replay não duplica o fim nem altera o resultado; Playthrough não ganha Flag nem Relation nova.

### Incremento 4 — Modifiers + POV enxuto
- Status: fechado (2026-11-19)
- Notas: Modifier vive só em personagem e só como filho de Flag consolidada. Dois caminhos convivem:
  - Declarado pelo autor: `ModifierDeclaration(relation_id, modifier_id, character_id)`. Função pura `available_modifiers` devolve só os que têm Flag correspondente.
  - Surgindo como Effect: `kind="MODIFIER"` com payload `"modifier_id:character_id"`. `propose_effects` propõe quando a Flag existe; `validate_effect` checa Flag + alvo é personagem. Commit só no Playthrough via `commit_modifier` (idempotente).
  - `Playthrough` ganhou o campo `modifiers`. Declarações ficam fora (argumentos das funções).
  - Zero escrita no World.
- POV do Jogador: função pura `build_player_pov(playthrough, current_tick, time_affects)` monta o pacote a partir das Flags consolidadas.
  - Convenções: Relation com predicate `"VISITOU"` → sala visitada; `"APRESENTOU"` → nome apresentado; Relation que envolve `"Jogador"` → relação conhecida.
  - `Flag` ganhou `consolidated_at_tick: int | None` (preenchido na criação/consolidação; `None` tratado como irrelevant em replay antigo).
  - Cada item carrega `TemporalMarker` (`valid_from`, `valid_until` opcional, tag `"permanent"` | `"irrelevant"` | None).
  - `TimeAffect` (declaração externa): source (flag_id ou modifier_id), target (chave do POV item), operation (`shorten` | `extend` | `set_permanent` | `set_irrelevant`), value.
  - Sempre reconstrói do zero (pura, total). Aplica TimeAffects depois da montagem base. Itens com `current_tick > valid_until` saem; permanent/irrelevant permanecem.
- GameMaster recebe o `PlayerPOV` já resolvido. Vetos puros: nome nunca apresentado, sala nunca visitada, tratar como permanente o que ainda está em janela (e o inverso), inversão grosseira de causalidade conhecida. Zero escrita em World ou Cast.
- Teste de aceite no kernel: Modifier não aparece sem Flag; ambos caminhos idempotentes; Relation `"Jogador VISITOU porão"` consolidada no tick 5 → POV contém a sala; Modifier `"envenenado"` + TimeAffect que seta `valid_until=7` → no tick 8 a sala some; GameMaster veta tratar a visita como permanente enquanto em janela. Nada escreve no World.

## Guia mínimo original (referência)

**O que precisa existir**

1. **Flag básica**  
   Criação a partir de ação do Player que não existia no World inicial.  
   Consolidação por verossimilhança via GameMaster (não fica pendente).  
   Travas: LLM não mata NPC, não aplica Modifier e não altera grafo sem Flag prévia.

2. **RECOEF mínimo**  
   - Relações (autor)  
   - Condições mínimas (autor)  
   - Efeitos possíveis (Progress propõe → GameMaster valida → World + notifica Cast)  

   Sem árvore de tags. Progress só conduz se o Módulo declarar direção.

3. **Condução opcional a fim de run**  
   Capacidade de ir a ENDING ou GAME_OVER quando o Módulo declarar.  
   Se o Módulo não declarar, Progress permanece vazio/observador.

4. **Modifiers simples**  
   Apenas em personagens (Jogador ou NPC).  
   Filhos de Flag.

5. **Sinal de POV do Jogador**  
   Enxuto, só do Jogador, passado ao GameMaster.  
   NPCs ficam em Cast.

6. **Unlocks (pode entrar depois do primeiro ciclo)**  
   Dois graus: mesma run e próxima run (esta só se não houve GAME_OVER).

**Critério de “saiu do chão”**  
Um Módulo de teste declara um RECOEF curto.  
O Jogador realiza uma ação que cria Flag.  
O Progress propõe um efeito.  
O GameMaster valida.  
World e Cast refletem o resultado.  
Com ou sem ENDING/GAME_OVER.

**Fora deste guia**  
Formato visual das Relações, resolução de condições múltiplas, detalhes finos de derivação, expansões maiores de World/GameMaster.

Comece pelo 1–3. O resto encaixa em cima.

### Incremento 5 — Unlock trigger (AND/OR)
- Status: fechado (2026-11-21)
- Notas: Unlock é classe própria (não Effect). Trigger = lista de `relation_id` + modo (`AND` ou `OR`). Quantidade livre (1 ou N).
  - Função pura `is_trigger_fulfilled`: AND exige todas as Relations com Flag; OR exige pelo menos uma. Só observa Flags consolidadas.
  - Função pura `concretize_unlock`: se trigger cumprido e run não é `GAME_OVER` → id entra em `Playthrough.permanent_unlocks`. Idempotente. Permanentes anteriores sobrevivem a qualquer GAME_OVER.
  - `Relation` ganhou campo opcional `unlocked_by` (forma B).
  - Ending não entra no trigger. Zero escrita no World.
  - Testes de kernel: AND de 2 só na segunda; OR na primeira; N=1 nos dois modos; GAME_OVER bloqueia esta run; replay idêntico.

### Grupos de narração (Unknown / Defined / atrás do escudo)
- Status: fechado (2026-11-21)
- Notas: Separação clara, sem colapsar os casos.
  - Unknown (marca calculada, não armazenada): Flag consolidada da Relation **e** ausente do PlayerPOV deste tick. Função pura `is_known` + `annotate_unknown` anexa `do_not_narrate=True` só nesse caso. Não veta.
  - Defined / atrás do escudo: Flag pode ser Known. Effect resolvido mas resultado ainda não observado. Função pura `annotate_behind_shield` (recebe set de `effect_id`) anexa sinal só no Effect. Não altera status Known/Unknown da Flag. Não veta.
  - Effects perceptíveis de Flag Unknown continuam podendo entrar no POV via `build_player_pov` quando a condição de se fazer notar for verdadeira.
  - Sinal `do_not_narrate` é apenas informativo para o Narrador. Zero escrita no World.
  - Testes mínimos de kernel cobrem os dois casos separados.

### Vertical slice — circuito Stage 1 + Stage 2 fechado
- Status: fechado (2026-11-28)
- Notas: primeiro jogo que roda de ponta a ponta só com a engine determinística (sem LLM, sem Narrador).
  - **Bugs corrigidos:** (1) commit de Effect seguido de `run_turn` estourava `SaveError world_mismatch`; (2) o save guardava só o World, e Playthrough/Cast/Flags se perdiam; (3) `consolidate_flag` e `commit_modifier` apagavam `permanent_unlocks` (agora usam `model_copy`); (4) com `run_end` preenchido o jogo ainda aceitava turnos.
  - **Também corrigidos:** `extend` era igual a `shorten`. Agora `shorten` aperta `valid_until` (nunca afrouxa) e `extend` soma `value` a uma janela limitada; janela aberta continua aberta. `flag_id` repetido com outra Relation é recusado (`create_flag` → `None`, `consolidate_flag` → `ValueError`); mesmo id + mesma Relation segue idempotente. Unlock que cita Relation inexistente nunca dispara.
  - **Persistência:** `GameState(world, playthrough, cast)`. O `Snapshot` guarda o conjunto com `state_id` (fingerprint do conjunto). Escrita aprovada pelo GameMaster vai por `record_state` (não pode mexer no tempo). `load_state` devolve tudo; `load_game` continua devolvendo só o World (contrato do Stage 1).
  - **Fim de run:** `run_turn` recusa com `ActionDenied(WhyDeny.RUN_ENDED)` quando `world.run_end` existe, sem tick, tempo ou save. O slot continua carregável; `end_game` segue sendo o apagamento explícito. `WhyDeny` tem 5 valores.
  - **Effect → fatos do World:** `Effect.changes: tuple[WorldChange, ...]`, com lista fechada de operações (`UNLOCK_DOOR`, `LOCK_DOOR`, `ADD_INVENTORY`, `REMOVE_INVENTORY`, `MOVE_ITEM`, `MOVE_ENTITY`). Só `commit_approved_effect` aplica. `veto_effect_changes` recusa com o valor do `WhyDeny` antes do commit. Nota 2026-12-01: o motivo passou a ser o valor do `WhyDeny` (WALL `target_not_found`). `payload` virou só descrição.
  - **GameMaster:** `commit_effect` e `end_run` (commit + save), e `play_step`, que conduz uma ação pelo circuito inteiro: tick → Flags dos triggers declarados → Progress propõe → GameMaster valida e veta → commit World/Cast → Modifiers → fim de run opcional → Unlocks → save.
  - **Módulo:** `Module.py` define as formas: `Module` (World inicial, Relations, Conditions, Effects, Unlocks, ModifierDeclarations, TimeAffects, triggers) com validação cruzada de ids, `bootstrap` e `RelationTrigger`. O trigger é o substituto determinístico do veredito de verossimilhança: o autor declara qual ação estruturada (verbo + sala/porta/item/Relation prévia) satisfaz uma Relation. O conteúdo fica fora da engine, em `alpha001/modules/<nome>/`.
  - **Demo:** `modules/heist/` (assalto curto, 9 ações; distrair o guarda, achar a chave, abrir o cofre, pegar as joias, fugir pelo beco → ENDING). O kernel `run_heist_kernel_tests` verifica Flags, fatos do World mudados, Cast notificado, Unlock e Modifier, POV, save/load completo, recusa depois do ENDING, DUPLICATE e determinismo (duas runs → estado idêntico).
  - **Fora do slice:** Stage 3 (Modos), Narrador/LLM, soft lock automático, objetos no POV, mecanismos de NPC no Cast.
  - Todos os kernels verdes (Stage 1 + Playthrough, Cast, Module, Heist e Imports).

## Em aberto (não bloqueia o início)

- Formato visual das Relações.  
- Ação que satisfaz duas Condições mínimas.  
- Grau fino de derivação pela LLM.  
- Objetos no POV.  
- Mecanismos de NPC (permanecem no Cast).

---

Journal vivo. Atualizar a cada decisão ou incremento relevante do Stage 2.
- 2026-12-19 — Fase 1 do Playthrough fechada (Corrosive Engine): `EffectKind` fechado (`MODIFIER` / `ENDING` / `GAME_OVER`) em `Effect.kind`, `EffectProposal.kind` e `RunEndResult.kind` (só `ENDING` / `GAME_OVER`), e `World.run_end` fechado em `ENDING` / `GAME_OVER` / `None`; `MODIFIER` aplicado passa a ser registrado em `Playthrough.applied_modifiers` e nunca entra em `World.effect_released` / `World.applied_effects`, sendo proposto uma única vez; A(1): `ENDING` / `GAME_OVER` / `MODIFIER` não podem declarar `changes`; B(1): removidos `Module.time_affects` e `Relation.unlocked_by`; `Module` recusa Effect normal ou `MODIFIER` sem `Condition` correspondente e mais de um Effect de fim na mesma `Relation`.
