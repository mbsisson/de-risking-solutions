###############################################################################
# Functions for running the main loop of SOFTMAX-ADVERSARIAL algorithm.
# - logIteration: log the results of a single iteration
# - logResults: log the final results of the algorithm after completion
# - setTheta: set the Theta parameter based on the nominal solution using the shortened formula
# - set_alpha: set alpha (exponential multiplier) to minimum required to guarantee cuts cut
# - set_tolAbs: set absolute tolerance to 1% of nominal exposure value
# - set_auto_parameters: set any enabled automatic parameters
# - drsk_algoLoop: THE ALGORITHM WORKFLOW. Runs the main loop of the SOFTMAX-ADVERSARIAL algorithm
#
# Blake Sisson mbs2246@columbia.edu
# 12/15/2026
###############################################################################
import math
import time
from drsk_utils import breakexit
from drsk_solve import drsk_norm, drsk_solve_model, drsk_set_soln, drsk_check_soln
from drsk_boosting import drsk_evalPhi_greedy


def logIteration(log, x, cost, Phi_L, Phi_max, zerothresh=1e-8):
    """Log the results of a single iteration.
    
    Parameters
    ----------
    log : Log object
        The log object to write to.
    x : dict
        The solution vector as a dictionary of variable names to values.
    cost : float
        The cost associated with the solution.
    Phi_L : float
        The Phi_L variable value.
    Phi_max : float
        The value of Phi_max.
    """
    log.joint("  > Cost:    %g\n"%cost)
    log.joint("  > Phi_L:   %g\n"%Phi_L)
    log.joint("  > Phi_max: %g\n"%Phi_max)
    log.joint("  Solution:\n")
    count = 0
    for var_name, var_val in x.items():
        if math.fabs(var_val) > zerothresh:
            count += 0
            log.joint("    %s = %g\n"%(var_name, var_val))
            if count >= 20:
                log.joint("    ...\n")
                break

    log.joint("===============================================================\n\n")


def logResults(alldata, iteration, elapsed_time, stopping_flag):
    """Log the final results of the algorithm after completion.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    iteration : int
        The number of iterations completed.
    elapsed_time : float
        The total elapsed time of the algorithm.
    stopping_flag : int
        Flag indicating the reason for stopping:
           -1. solver takes too long 
            0. reached max iterations
            1. achieved absolute tolerance
            2. achieved relative tolerance
            3. reduced Phi_max by sufficient amount
            4. impotent cuts (cuts stopped cutting)
    
    Returns
    -------
    str
        A string summarizing the results of the algorithm.
    """
    log = alldata['log']
    result_str = ""

    result_str += "Algorithm FINISHED after %d iterations in %g seconds\n"%(iteration, elapsed_time)

    # Report convergence reason
    if stopping_flag == 0:
        result_str += " *** Maximum iterations reached ***\n"
    elif stopping_flag == 1:
        result_str += " *** Achieved absolute tolerance ***\n"
    elif stopping_flag == 2:
        result_str += " *** Achieved relative tolerance ***\n"
    elif stopping_flag == 3:
        result_str += " *** Reduced Phi_max by sufficient amount ***\n"
    elif stopping_flag == 4:
        result_str += " *** Cuts stopped cutting ***\n"
    elif stopping_flag == -1:
        result_str += " *** Solver takes too long ***\n"
    else:
        result_str += " *** Unknown stopping reason (BUG) ***\n"

    # Report cost differential
    cost_initial = alldata['algo_data'][0]['cost']
    cost_final = alldata['algo_data'][iteration]['cost']
    cost_delta = (cost_final - cost_initial) / cost_initial
    result_str += " > Percent cost increase: %g\n"%cost_delta

    # Report Phi_max differential (special case: phi_max_initial = 0)
    Phi_max_initial = alldata['algo_data'][0]['Phi_max']
    Phi_max_final = alldata['algo_data'][iteration]['Phi_max']
    if Phi_max_initial < alldata['algo_data']['zerothresh']:
        result_str += " > Percent Phi_max decrease: Phi_max_initial is zero, so percent decrease is not meaningful.\n"
    else:
        Phi_max_delta = abs(Phi_max_final - Phi_max_initial) / Phi_max_initial
        result_str += " > Percent Phi_max decrease: %g\n"%Phi_max_delta
    
    # Log header
    headers = ['Iter', 'Cost', 'Phi_L', 'Phi_max', 'objval_est', 'objval_act', 'time']
    col_widths = [6, 12, 12, 12, 12, 12, 6]
    header_row = "".join(f"{headers[col]:<{col_widths[col]}}" for col in range(len(headers)))
    result_str += "%s\n"%header_row
    result_str += "-" * len(header_row) + "\n"

    # Log results per iteration
    for i in range(iteration + 1):
        cost = alldata['algo_data'][i]['cost']
        Phi_L = alldata['algo_data'][i]['Phi_L']
        Phi_max = alldata['algo_data'][i]['Phi_max']
        obj_val_est = cost + alldata['prob_data']['Theta'] * Phi_L
        obj_val_act = cost + alldata['prob_data']['Theta'] * Phi_max
        t = alldata['algo_data'][i]['time']
        row = [str(i), f"{cost:.6f}", f"{Phi_L:.6f}", f"{Phi_max:.6f}", f"{obj_val_est:.6f}", f"{obj_val_act:.6f}", f"{t:.2f}"]
        row_str = "".join(f"{row[col]:<{col_widths[col]}}" for col in range(len(headers)))
        result_str += "%s\n"%row_str

    log.joint(result_str)
    return result_str


def setTheta(alldata, log, cost_0, Phi_max_0):
    """Set the Theta parameter based on the nominal solution, using the shortened formula:
        (cost_0 / Phi_max_0) * sqrt(xi).  Note: Phi_max_0 expected to be non-zero, 
        otherwise the algorithm should have terminated.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    log : Log object
        The log object to write to.
    cost_0 : float
        The cost associated with the nominal solution.
    Phi_max_0 : float
        The Phi_max value associated with the nominal solution.
    """
    sqrt_xi = alldata['prob_data']['sqrt_xi']
    alldata['prob_data']['Theta'] = ((abs(cost_0)) / (Phi_max_0)) * sqrt_xi
    log.joint('Set Theta to %g\n'%alldata['prob_data']['Theta'])


def set_alpha(alldata, log, Phi_max_0):
    """Set alpha (exponential multiplier) to minimum required to guarantee cuts cut,
        or at most 150 (TODO make parameter or give reason for exact value).

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    log : Log object
        The log object to write to.
    Phi_max_0 : float
        The value of Phi(x) at the nominal solution.
    """
    I = alldata['struct_data']["numfeats"]
    Delta = alldata['algo_data']['tol_abs']
    alpha = (math.log(3*I) + max(0.0, math.log(Phi_max_0) / Delta)) / Delta
    log.joint('Theoretical convergence requries alpha = %g\n'%alpha)

    alpha = min(500.0, alpha)
    log.joint('Set alpha to %g\n'%alpha)
    alldata['algo_data']['alpha'] = alpha


def set_tolAbs(alldata, log, Phi_max_0):
    """Set absolute tolerance to 1% of nominal exposure value TODO give reason for .01 or make parameter
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    log : Log object
        The log object to write to.
    Phi_max_0 : float
        The value of Phi(x) at the nominal solution.
    """
    # Set absolute tolerance to 1% of nominal exposure value
    alldata['algo_data']['tol_abs'] = 0.01 * Phi_max_0
    log.joint('Set absolute tolerance to %g\n'%alldata['algo_data']['tol_abs'])


def set_auto_parameters(alldata, cost_0, Phi_max_0):
    """Set parameters automatically if auto-mode enabled. Such parameters include:
    
        1. Theta: set based on the nominal solution, using the shortened formula:
            (cost_0 / Phi_max_0) * sqrt(xi)
            Note: Phi_max_0 expected to be non-zero, otherwise the algorithm should have terminated.
        2. alpha: set to minimum required to guarantee cuts cut, or at most 150.
        3. absolute tolerance: set to 1% of nominal Phi(x) value.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    cost_0 : float
        The cost associated with the nominal solution.
    Phi_max_0 : float
        The Phi_max value associated with the nominal solution.
    """
    log = alldata['log']

    if alldata['prob_data']['Theta'] == 'auto':
        setTheta(alldata, log, cost_0, Phi_max_0)

    if alldata['algo_data']['tol_abs'] == 'auto':
        set_tolAbs(alldata, log, Phi_max_0)

    if alldata['algo_data']['alpha'] == 'auto':
        set_alpha(alldata, log, Phi_max_0)


def drsk_algoLoop(alldata):
    """Run the main loop of the SOFTMAX-ADVERSARIAL algorithm.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    
    Returns
    -------
    str
        A string summarizing the results of the algorithm.
    """
    retcode = 0
    log = alldata['log']
    start_algo_time = time.time()

    # Record how algorithm terminates: 0 = reached maxit, 1 = converged, 2 = early convergence (reduced phi_max)
    stopping_flag = 0

    x = {}  # x is copy of, NOT reference to, soln_vector_dcit
    x.update(alldata['algo_data']['soln_vector_dict'])
    Phi_L = alldata['algo_data']['Phi_L']
    cost = alldata['algo_data']['cost']

    ###### Handle 0th iteration separately #######
    iteration = 0
    alldata['algo_data']['iteration'] = iteration
    alldata['algo_data'][iteration] = {}
    start_iter_time = time.time()

    # Solve
    if alldata['algo_data']['soln_provided']:
        # Set x to initial solution provided (should not need to clear)
        x.update(alldata['algo_data']['init_soln_dict'])
        # Tell ampl what initial solution is
        drsk_set_soln(alldata, alldata['algo_data']['init_soln_dict'])
        solvecode = 0
        if alldata['breakpoints']: breakexit('Set solution to the one provided')

    else:
        # Solve the master problem for optimal (x, Phi_L)
        solvecode =  drsk_solve_model(alldata)
        drsk_check_soln(alldata)
        if alldata['breakpoints']: breakexit('Solved master problem')

    # Boosting step: Evaluate Phi(x*) and get z
    Phi_max = drsk_evalPhi_greedy(alldata, x)
    if alldata['breakpoints']: breakexit('Completed boosting step: evaluated Phi and stored z')

    # Set alpha, theta, absolute tolerance if automatic
    set_auto_parameters(alldata, cost, Phi_max)

    # Retireve parameters (done after potentially setting some automatically)
    tol_abs = alldata['algo_data']['tol_abs']
    tol_rel = alldata['algo_data']['tol_rel']
    maxits = alldata['algo_data']['maxits']
    Phi_reduction_goal = alldata['algo_data']['PhiReduc']
    zerothresh = alldata['algo_data']['zerothresh']
    cut_method = alldata['cut_data']['cut_method']

    # Store iteration
    end_iter_time = time.time()
    alldata['algo_data'][iteration]['cost'] = cost
    alldata['algo_data'][iteration]['Phi_L'] = Phi_L
    alldata['algo_data'][iteration]['Phi_max'] = Phi_max
    alldata['algo_data'][iteration]['time'] = end_iter_time - start_iter_time

    # Log progress
    log.joint("Completed iteration %d\n"%iteration)
    logIteration(log, x, cost, Phi_L, Phi_max, zerothresh)
    if alldata['breakpoints']: breakexit('Iteration results')

    # Convergence check
    if Phi_max <= Phi_L + tol_abs:
        log.joint("CONVERGED: achieved absolute tolerance\n")
        stopping_flag = 1
    elif Phi_max <= zerothresh or (Phi_max - Phi_L) / Phi_max <= tol_rel:
        log.joint("CONVERGED: achieved relative tolerance\n")
        stopping_flag = 2

    # Early convergence check
    if Phi_max <= Phi_reduction_goal * alldata['algo_data'][0]['Phi_max']:
        log.joint("CONVERGED: reduced Phi_max by sufficient amount\n")
        stopping_flag = 3

    # Terminate if solver takes too long
    if solvecode:
        log.joint("STOP: solver taking too long\n")
        stopping_flag = -1

    # Add cuts (if algorithm not done)
    if stopping_flag == 0:
        log.joint("Did NOT converge: add cut\n")
        max_violation = cut_method(alldata)
        if alldata['breakpoints']: breakexit('Computed cut. Run next iteration?')
        # Terminate if cuts don't cut
        if max_violation < zerothresh:
            stopping_flag = 4

    # If converged already, log and return
    if stopping_flag != 0:
        end_algo_time = time.time()
        elapsed_time = end_algo_time - start_algo_time
        return logResults(alldata, iteration, elapsed_time, stopping_flag)


    ###### Algorithm loop ######
    for iteration in range(1, maxits + 1):
        alldata['algo_data']['iteration'] = iteration
        alldata['algo_data'][iteration] = {}
        start_iter_time = time.time()

        # 4. Solve the master problem for optimal (x, Phi_L)
        solvecode =  drsk_solve_model(alldata)
        drsk_check_soln(alldata)
        norm_update_x = drsk_norm(alldata, x, alldata['algo_data']['soln_vector_dict'])
        x.update(alldata['algo_data']['soln_vector_dict'])
        Phi_L = alldata['algo_data']['Phi_L']
        cost = alldata['algo_data']['cost']
        if alldata['breakpoints']: breakexit('Solved master problem')

        # 5. Boosting step: Evaluate Phi(x*) and get z
        Phi_max = drsk_evalPhi_greedy(alldata, x)
        if alldata['breakpoints']: breakexit('Completed boosting step: evaluated Phi and stored z')

        # Store iteration
        end_iter_time = time.time()
        alldata['algo_data'][iteration]['cost'] = cost
        alldata['algo_data'][iteration]['Phi_L'] = Phi_L
        alldata['algo_data'][iteration]['Phi_max'] = Phi_max
        alldata['algo_data'][iteration]['time'] = end_iter_time - start_iter_time

        # Log progress
        log.joint("Completed iteration %d\n"%iteration)
        log.joint("Norm of update to nominal solution vector: %g\n"%norm_update_x)
        logIteration(log, x, cost, Phi_L, Phi_max, zerothresh)
        if alldata['breakpoints']: breakexit('Iteration results')

        # 6. Convergence check
        if Phi_max <= Phi_L + tol_abs:
            log.joint("CONVERGED: achieved absolute tolerance\n")
            stopping_flag = 1
            break
        elif Phi_max <= zerothresh or (Phi_max - Phi_L) / Phi_max <= tol_rel:
            log.joint("CONVERGED: achieved relative tolerance\n")
            stopping_flag = 2
            break

        # Early convergence check
        if Phi_max <= Phi_reduction_goal * alldata['algo_data'][0]['Phi_max']:
            log.joint("CONVERGED: reduced Phi_max by sufficient amount\n")
            stopping_flag = 2
            break

        # Terminate if solver takes too long
        if solvecode:
            log.joint("STOP: solver taking too long\n")
            stopping_flag = -1
            break

        # 9. Add cut
        log.joint("Did NOT converge: add cut\n")
        max_violation = cut_method(alldata)
        if alldata['breakpoints']: breakexit('Computed cut. Run next iteration?')
        # Terminate if cuts don't cut
        if max_violation < zerothresh:
            stopping_flag = 3
            break

    # Log results
    end_algo_time = time.time()
    elapsed_time = end_algo_time - start_algo_time
    return logResults(alldata, iteration, elapsed_time, stopping_flag)
