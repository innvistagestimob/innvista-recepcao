-- RMS, Fase 3: as três "portas" que o rms_coleta.py usa para gravar.
--
-- Por que existem: a API do Supabase só enxerga o schema public, e as tabelas
-- do RMS ficam no schema rm (fora do alcance do painel da recepção). Estas
-- funções ficam em public, mas só a chave secreta (service_role) pode
-- chamá-las; quem usa o painel com login comum não consegue.
--
-- Não criam tabela, não apagam nem alteram dado existente.

create or replace function public.rm_gravar_calendario(p_data date, p_fonte text, p_rows jsonb)
returns jsonb
language sql security definer set search_path = rm, pg_temp as $$
  select jsonb_build_object('recebidas', recebidas, 'alteradas', alteradas)
  from rm.gravar_calendario(p_data, p_fonte, p_rows);
$$;

create or replace function public.rm_gravar_reservas(p_rows jsonb)
returns integer
language sql security definer set search_path = rm, pg_temp as $$
  select rm.gravar_reservas(p_rows);
$$;

-- p_id nulo abre uma execução e devolve o número dela; com p_id, fecha.
create or replace function public.rm_execucao(p_id bigint, p_etapa text, p_status text, p_detalhes jsonb)
returns bigint
language plpgsql security definer set search_path = rm, pg_temp as $$
declare v_id bigint;
begin
  if p_id is null then
    insert into rm.execucao (etapa, status, detalhes)
    values (p_etapa, coalesce(p_status, 'rodando'), p_detalhes)
    returning id into v_id;
  else
    update rm.execucao
       set status = p_status, detalhes = p_detalhes,
           fim = case when p_status = 'rodando' then null else now() end
     where id = p_id
    returning id into v_id;
  end if;
  return v_id;
end $$;

revoke all on function public.rm_gravar_calendario(date, text, jsonb) from public, anon, authenticated;
revoke all on function public.rm_gravar_reservas(jsonb)               from public, anon, authenticated;
revoke all on function public.rm_execucao(bigint, text, text, jsonb)  from public, anon, authenticated;
grant execute on function public.rm_gravar_calendario(date, text, jsonb) to service_role;
grant execute on function public.rm_gravar_reservas(jsonb)               to service_role;
grant execute on function public.rm_execucao(bigint, text, text, jsonb)  to service_role;
