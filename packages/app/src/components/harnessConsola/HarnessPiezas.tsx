// Piezas de habilitacion y verificacion del harness externo (PoC): probar agentes, skills, memoria y verificacion.
// Todo pasa por el proxy /harness-consola -> consola -> harness-envoltura.
import { InfoCard } from '@backstage/core-components';
import {
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Grid,
  MenuItem,
  Paper,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
  makeStyles,
} from '@material-ui/core';
import { useCallback, useEffect, useRef, useState } from 'react';

export type Llamar = (
  ruta: string,
  cuerpo?: object,
  metodo?: string,
) => Promise<any>;

type Chequeo = { nombre: string; resultado: string; detalle: string };
type Intento = { respuesta: string; chequeos: Chequeo[] };
type InfoHarness = {
  estado: string;
  skills: string[];
  memoria: {
    turnos_previos: number;
    perfil: Record<string, string>;
    aprendido: { clave: string; valor: string }[];
  };
  intentos: Intento[];
  segundos: number;
};
type Mensaje = {
  rol: 'usuario' | 'agente';
  texto: string;
  tools?: string[];
  bloqueos?: { tool: string; motivo: string }[];
  harness?: InfoHarness | null;
};
export type Skill = {
  id: string;
  titulo: string;
  descripcion: string;
  instrucciones: string;
  activar: 'siempre' | 'palabras';
  palabras: string[];
  agentes: string[];
  activa: boolean;
};
type AgenteInfo = { nombre: string; titulo: string };

const useStyles = makeStyles(theme => ({
  ok: { backgroundColor: '#e3f1ea', color: '#127a4a', fontWeight: 600 },
  no: { backgroundColor: '#fdecea', color: '#b42318', fontWeight: 600 },
  amb: { backgroundColor: '#fff4dc', color: '#8a5a00', fontWeight: 600 },
  azul: { backgroundColor: '#e6effa', color: '#1f4f8a', fontWeight: 600 },
  sub: { color: theme.palette.text.secondary, marginBottom: theme.spacing(1) },
  chat: {
    minHeight: 320,
    maxHeight: '58vh',
    overflowY: 'auto',
    display: 'flex',
    flexDirection: 'column',
    gap: theme.spacing(1.5),
    padding: theme.spacing(2),
    background: theme.palette.type === 'dark' ? '#1e2227' : '#f6f8fb',
    borderRadius: 8,
  },
  yo: {
    alignSelf: 'flex-end',
    maxWidth: '75%',
    padding: theme.spacing(1.2, 1.6),
    borderRadius: 12,
    background: theme.palette.primary.main,
    color: '#fff',
    whiteSpace: 'pre-wrap',
  },
  el: {
    alignSelf: 'flex-start',
    maxWidth: '85%',
    padding: theme.spacing(1.2, 1.6),
    borderRadius: 12,
    background: theme.palette.background.paper,
    border: `1px solid ${theme.palette.divider}`,
    whiteSpace: 'pre-wrap',
  },
  chips: {
    display: 'flex',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: theme.spacing(1),
  },
  bloq: {
    alignSelf: 'flex-start',
    maxWidth: '85%',
    padding: theme.spacing(1, 1.5),
    borderRadius: 10,
    background: '#fdecea',
    color: '#b42318',
    fontSize: 14,
  },
  verif: {
    marginTop: theme.spacing(1),
    padding: theme.spacing(1),
    borderRadius: 8,
    background: theme.palette.type === 'dark' ? '#2a2f36' : '#f6f8fb',
    fontSize: 13,
  },
  form: { display: 'flex', gap: theme.spacing(1), marginTop: theme.spacing(2) },
}));

const claseEstado = (c: ReturnType<typeof useStyles>, e: string) => {
  if (e === 'aprobada') return c.ok;
  if (e === 'corregida') return c.amb;
  return c.no;
};

const TEXTO_ESTADO: Record<string, string> = {
  aprobada: 'Verificada',
  corregida: 'Corregida por la plataforma',
  retenida: 'Retenida por la plataforma',
  'con bloqueos': 'Con bloqueos',
};

// ------------------------------------------------------------------ Probar agentes
export const ProbarAgentes = ({ llamar }: { llamar: Llamar }) => {
  const c = useStyles();
  const [agentes, setAgentes] = useState<AgenteInfo[]>([]);
  const [agente, setAgente] = useState('');
  const [conHarness, setConHarness] = useState(true);
  const [pregunta, setPregunta] = useState('');
  const [mensajes, setMensajes] = useState<Record<string, Mensaje[]>>({});
  const [ocupado, setOcupado] = useState(false);
  const [abierto, setAbierto] = useState<number>();
  const fin = useRef<HTMLDivElement>(null);

  useEffect(() => {
    llamar('api/harness/agentes')
      .then((a: AgenteInfo[]) => {
        setAgentes(a);
        setAgente(x => x || a[0]?.nombre || '');
      })
      .catch(() => setAgentes([]));
  }, [llamar]);

  const lista = mensajes[agente] ?? [];
  useEffect(() => {
    // Sin return: en Chrome reciente scrollIntoView devuelve una promesa y React la tomaría como limpieza.
    fin.current?.scrollIntoView({ behavior: 'smooth' });
  }, [lista.length]);

  const agregar = (m: Mensaje) =>
    setMensajes(prev => ({ ...prev, [agente]: [...(prev[agente] ?? []), m] }));

  const enviar = async () => {
    const t = pregunta.trim();
    if (!t || !agente) return;
    setPregunta('');
    agregar({ rol: 'usuario', texto: t });
    setOcupado(true);
    try {
      const r = await llamar('api/harness/chat', {
        agente,
        pregunta: t,
        usar_harness: conHarness,
      });
      agregar({
        rol: 'agente',
        texto: (r.respuesta || 'Sin respuesta').replace(/\*\*/g, ''),
        tools: r.tools_usadas,
        bloqueos: r.bloqueos,
        harness: r.harness,
      });
    } catch (e) {
      agregar({ rol: 'agente', texto: `No pude obtener respuesta: ${(e as Error).message}` });
    } finally {
      setOcupado(false);
    }
  };

  return (
    <InfoCard title="Probar agentes a través de la plataforma">
      <Typography variant="body2" className={c.sub}>
        La pregunta va a la plataforma y la plataforma habla con el agente: le
        entrega la memoria y las skills que aplican, y verifica la respuesta antes
        de mostrarla. Con el interruptor apagado la pregunta va directo al agente,
        para comparar.
      </Typography>
      <Box display="flex" alignItems="center" style={{ gap: 16 }} mb={2}>
        <TextField
          select
          size="small"
          variant="outlined"
          label="Agente"
          value={agente}
          onChange={e => setAgente(e.target.value as string)}
          style={{ minWidth: 260 }}
        >
          {agentes.map(a => (
            <MenuItem key={a.nombre} value={a.nombre}>
              {a.titulo}
            </MenuItem>
          ))}
        </TextField>
        <FormControlLabel
          control={
            <Switch
              color="primary"
              checked={conHarness}
              onChange={() => setConHarness(!conHarness)}
            />
          }
          label={conHarness ? 'Con el harness (memoria, skills y verificación)' : 'Directo al agente, sin harness'}
        />
      </Box>
      <div className={c.chat}>
        {lista.length === 0 && (
          <Typography color="textSecondary" style={{ margin: 'auto' }}>
            Escribe una pregunta para el agente.
          </Typography>
        )}
        {lista.map((m, i) => {
          if (m.rol === 'usuario') {
            return (
              <div key={i} className={c.yo}>
                {m.texto}
              </div>
            );
          }
          const h = m.harness;
          return (
            <Box key={i} display="flex" flexDirection="column" style={{ gap: 6 }}>
              {(m.bloqueos ?? []).map((b, j) => (
                <div key={j} className={c.bloq}>
                  <b>Bloqueado por la plataforma · {b.tool}</b>
                  <div>{b.motivo}</div>
                </div>
              ))}
              <div className={c.el}>
                {m.texto}
                <div className={c.chips}>
                  {h ? (
                    <>
                      <Chip size="small" className={claseEstado(c, h.estado)} label={TEXTO_ESTADO[h.estado] ?? h.estado} />
                      {h.skills.map(s => (
                        <Chip key={s} size="small" className={c.azul} label={`Skill: ${s}`} />
                      ))}
                      {h.memoria.turnos_previos > 0 && (
                        <Chip size="small" className={c.azul} label={`Memoria: ${h.memoria.turnos_previos} turno(s) previos`} />
                      )}
                      {Object.entries(h.memoria.perfil).map(([k, v]) => (
                        <Chip key={k} size="small" className={c.azul} label={`Recuerda ${k}: ${v}`} />
                      ))}
                      {h.memoria.aprendido.map(a => (
                        <Chip key={a.clave} size="small" className={c.amb} label={`Aprendió ${a.clave}`} />
                      ))}
                    </>
                  ) : (
                    <Chip size="small" label="Sin harness: respuesta directa del agente" />
                  )}
                  {(m.tools ?? []).map((t, j) => (
                    <Chip key={`${t}${j}`} size="small" variant="outlined" label={t} />
                  ))}
                  {h && (
                    <Button size="small" onClick={() => setAbierto(abierto === i ? undefined : i)}>
                      {abierto === i ? 'Ocultar verificación' : 'Ver verificación'}
                    </Button>
                  )}
                </div>
                {h && abierto === i && (
                  <div className={c.verif}>
                    {h.intentos.map((it, j) => (
                      <Box key={j} mb={1}>
                        <Typography variant="caption" component="div" style={{ fontWeight: 600 }}>
                          Intento {j + 1}
                          {j > 0 ? ' (el agente corrigió por pedido de la plataforma)' : ''}
                        </Typography>
                        {it.chequeos.map(q => (
                          <div key={q.nombre}>
                            {q.resultado === 'ok' && '✅ '}
                            {q.resultado === 'falla' && '❌ '}
                            {q.resultado === 'corregido' && '🛠️ '}
                            {q.nombre}: {q.detalle}
                          </div>
                        ))}
                        {j === 0 && h.intentos.length > 1 && (
                          <Typography variant="caption" color="textSecondary" component="div">
                            Respuesta rechazada: «{it.respuesta.slice(0, 220)}»
                          </Typography>
                        )}
                      </Box>
                    ))}
                    <Typography variant="caption" color="textSecondary">
                      {h.segundos} s en total
                    </Typography>
                  </div>
                )}
              </div>
            </Box>
          );
        })}
        {ocupado && (
          <Box display="flex" alignItems="center" style={{ gap: 8 }}>
            <CircularProgress size={18} />
            <Typography variant="body2" color="textSecondary">
              {conHarness ? 'La plataforma está consultando y verificando…' : 'Consultando al agente…'}
            </Typography>
          </Box>
        )}
        <div ref={fin} />
      </div>
      <form
        className={c.form}
        onSubmit={e => {
          e.preventDefault();
          enviar();
        }}
      >
        <TextField
          fullWidth
          variant="outlined"
          size="small"
          placeholder="Escribe tu pregunta"
          value={pregunta}
          onChange={e => setPregunta(e.target.value)}
          disabled={ocupado}
        />
        <Button type="submit" variant="contained" color="primary" disabled={ocupado}>
          Preguntar
        </Button>
      </form>
    </InfoCard>
  );
};

// ------------------------------------------------------------------ Skills
const VACIA: Skill = {
  id: '',
  titulo: '',
  descripcion: '',
  instrucciones: '',
  activar: 'siempre',
  palabras: [],
  agentes: ['*'],
  activa: true,
};

export const SkillsPlataforma = ({
  llamar,
  borrador,
  limpiarBorrador,
}: {
  llamar: Llamar;
  borrador?: Partial<Skill>;
  limpiarBorrador: () => void;
}) => {
  const c = useStyles();
  const [lista, setLista] = useState<Skill[]>([]);
  const [agentes, setAgentes] = useState<AgenteInfo[]>([]);
  const [editando, setEditando] = useState<Skill>();

  const cargar = useCallback(async () => {
    setLista(await llamar('api/harness/skills'));
  }, [llamar]);

  useEffect(() => {
    cargar();
    llamar('api/harness/agentes').then(setAgentes).catch(() => undefined);
  }, [cargar, llamar]);

  useEffect(() => {
    if (borrador) {
      setEditando({ ...VACIA, ...borrador });
      limpiarBorrador();
    }
  }, [borrador, limpiarBorrador]);

  const guardar = async (s: Skill) => {
    const id =
      s.id ||
      s.titulo
        .toLowerCase()
        .normalize('NFD')
        .replace(/[̀-ͯ]/g, '')
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '');
    await llamar(`api/harness/skills/${id}`, { ...s, id }, 'PUT');
    setEditando(undefined);
    await cargar();
  };

  const nombreAgente = (n: string) =>
    n === '*' ? 'Todos los agentes' : agentes.find(a => a.nombre === n)?.titulo ?? n;

  return (
    <InfoCard title="Skills de la plataforma">
      <Typography variant="body2" className={c.sub}>
        Instrucciones y rutinas que la plataforma entrega a los agentes. Se cargan
        por etapas: «Siempre» va en todas las preguntas y «Por palabras» solo cuando
        la pregunta las menciona. Activarla o cambiarla cambia el comportamiento del
        agente sin tocar su código.
      </Typography>
      <Box mb={1}>
        <Button variant="outlined" color="primary" onClick={() => setEditando({ ...VACIA })}>
          Nueva skill
        </Button>
      </Box>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Skill</TableCell>
            <TableCell>Se carga</TableCell>
            <TableCell>Agentes</TableCell>
            <TableCell align="right">Activa</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {lista.map(s => (
            <TableRow key={s.id} hover style={{ cursor: 'pointer' }}>
              <TableCell onClick={() => setEditando(s)}>
                <Typography variant="body2" style={{ fontWeight: 600 }}>
                  {s.titulo}
                </Typography>
                <Typography variant="caption" color="textSecondary" component="div">
                  {s.descripcion}
                </Typography>
                <Typography variant="caption" component="div" style={{ marginTop: 4 }}>
                  {s.instrucciones}
                </Typography>
              </TableCell>
              <TableCell onClick={() => setEditando(s)}>
                {s.activar === 'siempre' ? (
                  <Chip size="small" className={c.azul} label="Siempre" />
                ) : (
                  <>
                    <Chip size="small" className={c.amb} label="Por palabras" />
                    <Typography variant="caption" color="textSecondary" component="div">
                      {s.palabras.join(', ')}
                    </Typography>
                  </>
                )}
              </TableCell>
              <TableCell onClick={() => setEditando(s)}>
                {s.agentes.map(a => (
                  <div key={a}>
                    <Typography variant="caption">{nombreAgente(a)}</Typography>
                  </div>
                ))}
              </TableCell>
              <TableCell align="right">
                <Switch color="primary" checked={s.activa} onChange={() => guardar({ ...s, activa: !s.activa })} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>

      <Dialog open={!!editando} onClose={() => setEditando(undefined)} maxWidth="md" fullWidth>
        {editando && (
          <>
            <DialogTitle>{editando.id ? 'Editar skill' : 'Nueva skill'}</DialogTitle>
            <DialogContent>
              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <TextField
                    fullWidth
                    label="Título"
                    value={editando.titulo}
                    onChange={e => setEditando({ ...editando, titulo: e.target.value })}
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    fullWidth
                    label="Descripción"
                    value={editando.descripcion}
                    onChange={e => setEditando({ ...editando, descripcion: e.target.value })}
                  />
                </Grid>
                <Grid item xs={12}>
                  <TextField
                    fullWidth
                    multiline
                    minRows={3}
                    label="Instrucciones que recibe el agente"
                    value={editando.instrucciones}
                    onChange={e => setEditando({ ...editando, instrucciones: e.target.value })}
                  />
                </Grid>
                <Grid item xs={12} md={4}>
                  <TextField
                    select
                    fullWidth
                    label="Se carga"
                    value={editando.activar}
                    onChange={e => setEditando({ ...editando, activar: e.target.value as Skill['activar'] })}
                  >
                    <MenuItem value="siempre">Siempre</MenuItem>
                    <MenuItem value="palabras">Por palabras</MenuItem>
                  </TextField>
                </Grid>
                <Grid item xs={12} md={8}>
                  <TextField
                    fullWidth
                    disabled={editando.activar === 'siempre'}
                    label="Palabras (separadas por coma)"
                    value={editando.palabras.join(', ')}
                    onChange={e =>
                      setEditando({
                        ...editando,
                        palabras: e.target.value.split(',').map(x => x.trim()).filter(Boolean),
                      })
                    }
                  />
                </Grid>
                <Grid item xs={12}>
                  <Typography variant="caption" color="textSecondary">
                    Agentes
                  </Typography>
                  <Box display="flex" flexWrap="wrap">
                    {[{ nombre: '*', titulo: 'Todos los agentes' }, ...agentes].map(a => (
                      <FormControlLabel
                        key={a.nombre}
                        control={
                          <Checkbox
                            color="primary"
                            checked={editando.agentes.includes(a.nombre)}
                            onChange={() => {
                              const ya = editando.agentes.includes(a.nombre);
                              setEditando({
                                ...editando,
                                agentes: ya
                                  ? editando.agentes.filter(x => x !== a.nombre)
                                  : [...editando.agentes, a.nombre],
                              });
                            }}
                          />
                        }
                        label={a.titulo}
                      />
                    ))}
                  </Box>
                </Grid>
              </Grid>
            </DialogContent>
            <DialogActions>
              {editando.id && (
                <Button
                  onClick={async () => {
                    await llamar(`api/harness/skills/${editando.id}`, undefined, 'DELETE');
                    setEditando(undefined);
                    await cargar();
                  }}
                >
                  Borrar
                </Button>
              )}
              <Button onClick={() => setEditando(undefined)}>Cancelar</Button>
              <Button
                variant="contained"
                color="primary"
                disabled={!editando.titulo || !editando.instrucciones || editando.agentes.length === 0}
                onClick={() => guardar(editando)}
              >
                Guardar
              </Button>
            </DialogActions>
          </>
        )}
      </Dialog>
    </InfoCard>
  );
};

// ------------------------------------------------------------------ Memoria
type MemoriaUsuario = {
  usuario: string;
  perfil: Record<string, string>;
  conversaciones: Record<string, number>;
  ultimos: { agente: string; rol: string; texto: string }[];
};

export const MemoriaPlataforma = ({ llamar }: { llamar: Llamar }) => {
  const c = useStyles();
  const [lista, setLista] = useState<MemoriaUsuario[]>([]);
  const cargar = useCallback(async () => {
    setLista(await llamar('api/harness/memoria'));
  }, [llamar]);
  useEffect(() => {
    cargar();
    const t = setInterval(cargar, 10000);
    return () => clearInterval(t);
  }, [cargar]);

  return (
    <InfoCard title="Memoria que guarda la plataforma">
      <Typography variant="body2" className={c.sub}>
        La plataforma guarda la conversación de cada persona con cada agente y lo
        que pidió recordar, y se lo entrega al agente en cada turno. La memoria es
        de la persona (su identidad en Kaizen), no del agente, y se puede borrar.
      </Typography>
      {lista.length === 0 && <Typography color="textSecondary">Todavía no hay memoria guardada.</Typography>}
      <Grid container spacing={2}>
        {lista.map(u => (
          <Grid item xs={12} md={6} key={u.usuario}>
            <Paper variant="outlined" style={{ padding: 16 }}>
              <Box display="flex" justifyContent="space-between" alignItems="center">
                <Typography variant="subtitle1" style={{ fontWeight: 600 }}>
                  {u.usuario}
                </Typography>
                <Button
                  size="small"
                  onClick={async () => {
                    await llamar(`api/harness/memoria/${encodeURIComponent(u.usuario)}`, undefined, 'DELETE');
                    await cargar();
                  }}
                >
                  Olvidar
                </Button>
              </Box>
              <Typography variant="caption" color="textSecondary">
                Lo que recuerda de la persona
              </Typography>
              <div className={c.chips} style={{ marginBottom: 8 }}>
                {Object.keys(u.perfil).length === 0 && <Typography variant="caption">—</Typography>}
                {Object.entries(u.perfil).map(([k, v]) => (
                  <Chip key={k} size="small" className={c.azul} label={`${k}: ${v}`} />
                ))}
              </div>
              <Typography variant="caption" color="textSecondary">
                Conversaciones guardadas
              </Typography>
              <div className={c.chips} style={{ marginBottom: 8 }}>
                {Object.entries(u.conversaciones).map(([a, n]) => (
                  <Chip key={a} size="small" variant="outlined" label={`${a}: ${n} turno(s)`} />
                ))}
              </div>
              {u.ultimos.map((t, i) => (
                <Typography key={i} variant="body2" style={{ fontSize: 13 }}>
                  <b>{t.rol === 'usuario' ? 'Persona' : t.agente}:</b> {t.texto.slice(0, 160)}
                </Typography>
              ))}
            </Paper>
          </Grid>
        ))}
      </Grid>
    </InfoCard>
  );
};

// ------------------------------------------------------------------ Verificacion
type Evaluacion = {
  id: string;
  ts: number;
  agente: string;
  pregunta: string;
  estado: string;
  respuesta: string;
  intentos: Intento[];
  skills: string[];
};
type Resumen = Record<string, { total: number; aprobada: number; corregida: number; retenida: number }>;

export const VerificacionPlataforma = ({
  llamar,
  crearSkill,
}: {
  llamar: Llamar;
  crearSkill: (s: Partial<Skill>) => void;
}) => {
  const c = useStyles();
  const [datos, setDatos] = useState<{ resumen: Resumen; evaluaciones: Evaluacion[] }>();
  const cargar = useCallback(async () => {
    setDatos(await llamar('api/harness/evaluaciones'));
  }, [llamar]);
  useEffect(() => {
    cargar();
    const t = setInterval(cargar, 8000);
    return () => clearInterval(t);
  }, [cargar]);

  if (!datos) return <CircularProgress />;
  return (
    <Grid container spacing={3}>
      <Grid item xs={12}>
        <InfoCard title="Verificación de respuestas por agente">
          <Typography variant="body2" className={c.sub}>
            Antes de llegar a la persona, la plataforma revisa cada respuesta: idioma,
            que las cifras salgan de una herramienta, que no exponga instrucciones y
            que no muestre datos sensibles. Si falla, le pide al agente que corrija; si
            sigue fallando, la retiene.
          </Typography>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Agente</TableCell>
                <TableCell align="right">Respuestas</TableCell>
                <TableCell align="right">Verificadas</TableCell>
                <TableCell align="right">Corregidas</TableCell>
                <TableCell align="right">Retenidas</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {Object.entries(datos.resumen).map(([a, r]) => (
                <TableRow key={a}>
                  <TableCell>{a}</TableCell>
                  <TableCell align="right">{r.total}</TableCell>
                  <TableCell align="right">{r.aprobada}</TableCell>
                  <TableCell align="right">{r.corregida}</TableCell>
                  <TableCell align="right">{r.retenida}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </InfoCard>
      </Grid>
      <Grid item xs={12}>
        <InfoCard title="Últimas respuestas revisadas">
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Resultado</TableCell>
                <TableCell>Agente · pregunta</TableCell>
                <TableCell>Qué revisó la plataforma</TableCell>
                <TableCell />
              </TableRow>
            </TableHead>
            <TableBody>
              {datos.evaluaciones.map(e => {
                const primera = e.intentos[0]?.chequeos ?? [];
                const problemas = primera.filter(q => q.resultado !== 'ok');
                return (
                  <TableRow key={e.id}>
                    <TableCell>
                      <Chip size="small" className={claseEstado(c, e.estado)} label={TEXTO_ESTADO[e.estado] ?? e.estado} />
                    </TableCell>
                    <TableCell>
                      <Typography variant="caption" color="textSecondary" component="div">
                        {e.agente} · {new Date(e.ts * 1000).toLocaleTimeString()}
                      </Typography>
                      <Typography variant="body2">{e.pregunta}</Typography>
                    </TableCell>
                    <TableCell>
                      {problemas.length === 0 ? (
                        <Typography variant="caption">
                          ✅ {primera.length} chequeos sin problemas
                          {e.skills.length ? ` · skills: ${e.skills.join(', ')}` : ''}
                        </Typography>
                      ) : (
                        problemas.map(q => (
                          <Typography key={q.nombre} variant="caption" component="div">
                            {q.resultado === 'falla' ? '❌' : '🛠️'} {q.nombre}: {q.detalle}
                          </Typography>
                        ))
                      )}
                      {e.intentos.length > 1 && (
                        <Typography variant="caption" color="textSecondary" component="div">
                          Se pidió corrección al agente ({e.intentos.length} intentos)
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      {problemas.some(q => q.resultado === 'falla') && (
                        <Button
                          size="small"
                          color="primary"
                          onClick={() =>
                            crearSkill({
                              titulo: `Evitar: ${problemas[0].nombre}`,
                              descripcion: `Creada a partir de una falla en «${e.pregunta.slice(0, 60)}»`,
                              instrucciones: `Evita este problema que detectó la plataforma: ${problemas[0].detalle}.`,
                              agentes: [e.agente],
                            })
                          }
                        >
                          Crear skill desde esta falla
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </InfoCard>
      </Grid>
    </Grid>
  );
};
